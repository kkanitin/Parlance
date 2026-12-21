"""``parlance dataset ...``: download sources, build a public test set, review it."""

import json
from collections import Counter
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from parlance.config import PROJECT_ROOT, get_settings
from parlance.corpus.build import (
    TERM_RULES,
    TermLabeller,
    build_corpus,
    reviewed_item_ids,
    write_memory_csv,
    write_test_set,
)
from parlance.corpus.download import sync_files
from parlance.corpus.manifest import load_manifest, save_manifest
from parlance.corpus.review import (
    ReviewSheetError,
    agreement,
    apply_review,
    export_sheet,
    read_sheet,
    sample_items,
    write_relabel_sheet,
)
from parlance.corpus.round_trip import RoundTripError, back_items, forward_items, load_native
from parlance.corpus.split import (
    DEFAULT_HELD_OUT_PER_DIRECTION,
    DEFAULT_SPLIT_SEED,
    DEFAULT_TUNING_PER_DIRECTION,
    write_split,
)
from parlance.corpus.subset import find_memory_hits, subset_path, write_subsets
from parlance.eval.dataset import DatasetError, EvalItem, label_problems, load_dataset
from parlance.eval.scoring_cli import read_manifest, read_results, run_items
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.models import GlossaryTerm
from parlance.pipeline.factory import build_pipeline

dataset_app = typer.Typer(help="Build and review public test sets.", no_args_is_help=True)

DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
TEST_SET_NAME = "test_set.jsonl"
MEMORY_NAME = "translation_memory.csv"
GLOSSARY_NAME = "glossary.csv"
REPORT_NAME = "build_report.json"

ManifestArgument = Annotated[
    Path,
    typer.Argument(exists=True, dir_okay=False, help="Dataset manifest (sources.json)."),
]
RawDirOption = Annotated[
    Path, typer.Option("--raw-dir", file_okay=False, help="Git-ignored raw download directory.")
]


def _fail(message: str) -> typer.Exit:
    typer.secho(message, fg=typer.colors.RED, err=True)
    return typer.Exit(1)


def _glossary(path: Path) -> list[GlossaryTerm]:
    try:
        return read_glossary_csv(path)
    except GlossaryImportError as exc:
        raise _fail(str(exc)) from exc


@dataset_app.command("download")
def download(manifest_path: ManifestArgument, raw_dir: RawDirOption = DEFAULT_RAW_DIR) -> None:
    """Fetch every source file into data/raw/ and pin its sha256 in the manifest.

    Files already on disk (e.g. saved by hand from a site that blocks scripts)
    are only verified.
    """
    manifest = load_manifest(manifest_path)
    statuses = sync_files(manifest, raw_dir)
    for s in statuses:
        colour = typer.colors.RED if s.status in ("missing", "checksum_mismatch") else None
        typer.secho(f"  {s.status:<17} {s.doc_id} [{s.lang}] {s.path} {s.detail}", fg=colour)
    save_manifest(manifest, manifest_path)
    if any(s.status in ("missing", "checksum_mismatch") for s in statuses):
        raise typer.Exit(1)


@dataset_app.command("build")
def build(
    manifest_path: ManifestArgument,
    raw_dir: RawDirOption = DEFAULT_RAW_DIR,
    force: Annotated[
        bool,
        typer.Option(help="Overwrite a test set that already holds imported review decisions."),
    ] = False,
) -> None:
    """Align the documents and write the test set, translation memory and build report.

    Outputs go next to the manifest; the glossary is read from glossary.csv there.
    A rebuild resets every item to "pending", so it refuses to overwrite a test
    set with reviewed items unless --force is given.
    """
    manifest = load_manifest(manifest_path)
    out_dir = manifest_path.parent
    if not force:
        try:
            reviewed = reviewed_item_ids(out_dir / TEST_SET_NAME)
        except DatasetError as exc:
            raise _fail(str(exc)) from exc
        if reviewed:
            raise _fail(
                f"{out_dir / TEST_SET_NAME} has {len(reviewed)} reviewed items; rebuilding "
                "would discard their review decisions. Start a new dataset version, or pass "
                "--force to overwrite."
            )
    glossary = _glossary(out_dir / GLOSSARY_NAME)
    try:
        result = build_corpus(manifest, raw_dir, glossary)
    except (FileNotFoundError, ValueError) as exc:
        raise _fail(str(exc)) from exc
    write_test_set(result.items, out_dir / TEST_SET_NAME)
    write_memory_csv(result.memory_rows, out_dir / MEMORY_NAME)
    summary = result.summary()
    (out_dir / REPORT_NAME).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for problem in label_problems(result.items, glossary + reverse_terms(glossary)):
        typer.secho(f"label warning: {problem}", fg=typer.colors.YELLOW, err=True)
    typer.echo(
        f"{summary['items']} items {summary['items_per_direction']}, "
        f"{summary['items_with_expected_terms']} with expected terms; "
        f"{summary['memory_rows']} memory rows "
        f"({summary['memory_dropped_for_leakage']} dropped for leakage). "
        f"Details: {out_dir / REPORT_NAME}"
    )


DEFAULT_SUBSET_SIZES = "s=50,m=150"
DEFAULT_SUBSET_SEED = 20261108


def _parse_sizes(text: str) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for part in text.split(","):
        name, _, count = part.strip().partition("=")
        if not name.isalnum() or not count.isdigit():
            raise typer.BadParameter(f"expected name=count pairs like s=50,m=150, got {text!r}")
        sizes[name.lower()] = int(count)
    return sizes


def _memory_hits(test_set: Path, items: list[EvalItem]) -> tuple[set[str], dict[str, object]]:
    """Items whose `full` prompt gets a translation memory example, using glossary.csv and
    translation_memory.csv next to ``test_set`` and the current memory settings (no model
    is called), and how they were found."""
    glossary_csv = test_set.parent / GLOSSARY_NAME
    memory_csv = test_set.parent / MEMORY_NAME
    if not memory_csv.exists():
        return set(), {"file": None}
    settings = get_settings()
    pipeline = build_pipeline(
        settings,
        glossary_csv=glossary_csv if glossary_csv.exists() else None,
        memory_file=memory_csv,
    )
    memory = {
        "file": MEMORY_NAME,
        "embedder": settings.embedder,
        "limit": settings.memory_limit,
        "min_score": settings.memory_min_score,
    }
    return find_memory_hits(items, pipeline.prepare), memory


@dataset_app.command("subset")
def subset(
    test_set: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="The full test set (JSONL).")
    ],
    sizes: Annotated[
        str,
        typer.Option(help="Comma-separated name=items, smallest first; each is inside the next."),
    ] = DEFAULT_SUBSET_SIZES,
    seed: Annotated[int, typer.Option(help="Seed for the draw; recorded in subsets.json.")] = (
        DEFAULT_SUBSET_SEED
    ),
) -> None:
    """Write smaller fixed test sets next to TEST_SET (test_set.<name>.jsonl).

    They mirror the full set by direction, document, whether an item has expected terms
    and whether translation memory finds a match for it (using glossary.csv and
    translation_memory.csv next to TEST_SET, and the current memory settings; no model
    is called). Cheaper and faster to run, but they show only larger differences; use
    the full set for published numbers. Regenerate them rather than editing by hand.
    """
    size_map = _parse_sizes(sizes)
    try:
        items = load_dataset(test_set)
    except DatasetError as exc:
        raise _fail(str(exc)) from exc
    memory_hits, memory = _memory_hits(test_set, items)
    try:
        written = write_subsets(test_set, size_map, seed, memory_hits, memory)
    except (DatasetError, ValueError) as exc:
        raise _fail(str(exc)) from exc
    for path in written:
        items = load_dataset(path)
        with_terms = sum(bool(i.expected_terms) for i in items)
        typer.echo(f"{path}: {len(items)} items, {with_terms} with expected terms")


@dataset_app.command("split")
def split(
    test_set: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="The full test set (JSONL).")
    ],
    tuning: Annotated[
        int, typer.Option(help="Tuning items per direction, drawn from the M subset.")
    ] = DEFAULT_TUNING_PER_DIRECTION,
    held_out: Annotated[
        int, typer.Option(help="Held-out items per direction, drawn from the full set minus M.")
    ] = DEFAULT_HELD_OUT_PER_DIRECTION,
    seed: Annotated[int, typer.Option(help="Seed for the draw; recorded in split.json.")] = (
        DEFAULT_SPLIT_SEED
    ),
) -> None:
    """Write a tuning set and a held-out set next to TEST_SET (PAR-199).

    The tuning set (test_set.tuning.jsonl) is drawn from the M subset; the held-out set
    (test_set.held_out.jsonl) from the full set minus M, sharing no item, mirrored twin or
    text with S, M or the tuning set. Both are stratified within each direction like S/M
    and recorded by item id, seed and sha256 in split.json. Tune on the tuning set; run the
    held-out set only at milestones. Run `dataset subset` first; regenerate rather than
    editing by hand.
    """
    m_set = subset_path(test_set, "m")
    if not m_set.exists():
        raise _fail(f"{m_set} not found; run `parlance dataset subset {test_set}` first")
    try:
        items = load_dataset(test_set)
    except DatasetError as exc:
        raise _fail(str(exc)) from exc
    memory_hits, memory = _memory_hits(test_set, items)
    try:
        written = write_split(
            test_set,
            m_set,
            tuning=tuning,
            held_out=held_out,
            seed=seed,
            memory_hits=memory_hits,
            memory=memory,
        )
    except (DatasetError, ValueError) as exc:
        raise _fail(str(exc)) from exc
    for path in written:
        chosen = load_dataset(path)
        directions = ", ".join(
            f"{direction}: {n}"
            for direction, n in Counter(item.pair_label for item in chosen).items()
        )
        typer.echo(f"{path}: {len(chosen)} items ({directions})")


@dataset_app.command("review-export")
def review_export(
    test_set: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="Review sheet (CSV).")],
    glossary_csv: Annotated[Path, typer.Option("--glossary-csv", exists=True, dir_okay=False)],
    only_pending: Annotated[bool, typer.Option(help="Only items not yet reviewed.")] = True,
    sample: Annotated[
        int | None,
        typer.Option(
            help="Export a seeded sample of this many items, stratified by direction and "
            "document (for a second reviewer's agreement check)."
        ),
    ] = None,
    seed: Annotated[int, typer.Option(help="Random seed for --sample; record it.")] = 0,
) -> None:
    """Write a review sheet (one row per item) for native-speaker reviewers."""
    try:
        items = load_dataset(test_set)
    except DatasetError as exc:
        raise _fail(str(exc)) from exc
    if only_pending:
        items = [i for i in items if i.review_status in (None, "pending")]
    note = ""
    if sample is not None:
        try:
            items = sample_items(items, sample, seed)
        except ValueError as exc:
            raise _fail(str(exc)) from exc
        note = f" (sample of {sample}, seed {seed})"
    glossary = _glossary(glossary_csv)
    export_sheet(items, glossary + reverse_terms(glossary), out)
    typer.echo(f"Wrote {len(items)} rows to {out}{note}")


@dataset_app.command("relabel-terms")
def relabel_terms(
    test_set: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    glossary_csv: Annotated[
        Path,
        typer.Option("--glossary-csv", exists=True, dir_okay=False, help="Glossary to label from."),
    ],
    out: Annotated[Path, typer.Option("--out", dir_okay=False, help="Review sheet (CSV).")],
    reviewer: Annotated[
        str, typer.Option(help="Reviewer column for the rows: who or what labelled them.")
    ],
    rule: Annotated[
        str,
        typer.Option(
            help="source: a term is expected wherever its source term is in the source, "
            "whatever the reference says. source-and-reference: also needs the target term "
            "in the reference (the build's rule up to v0.2)."
        ),
    ] = "source",
    force: Annotated[bool, typer.Option(help="Overwrite --out if it exists.")] = False,
) -> None:
    """Write a review sheet that relabels expected terms by a rule (offline).

    One `fix` row per item whose labels change. Check the sheet, edit rows if needed,
    then apply it with `dataset review-import`. Fixed items get review_status `fixed`.
    """
    if rule not in TERM_RULES:
        raise _fail(f"--rule must be one of {TERM_RULES}, got {rule!r}")
    if out.exists() and not force:
        raise _fail(f"{out} exists; pass --force to overwrite it (a checked sheet would be lost)")
    try:
        items = load_dataset(test_set)
    except DatasetError as exc:
        raise _fail(str(exc)) from exc
    glossary = _glossary(glossary_csv)
    labellers: dict[str, TermLabeller] = {}
    labels: dict[str, list[str]] = {}
    for item in items:
        domain = item.domain or ""
        if domain not in labellers:
            labellers[domain] = TermLabeller(glossary, domain, rule)
        labels[item.id] = labellers[domain].label(
            item.source_lang, item.target_lang, item.source, item.reference
        )
    written = write_relabel_sheet(
        items, labels, glossary + reverse_terms(glossary), out, reviewer=reviewer, rule=rule
    )
    labelled = sum(1 for terms in labels.values() if terms)
    typer.echo(
        f"Wrote {written} rows to {out}: items whose labels change under rule {rule!r} "
        f"({labelled} of {len(items)} items have at least one expected term under it)"
    )


@dataset_app.command("review-import")
def review_import(
    test_set: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    sheet: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Apply a filled review sheet to the test set in place (rejected items are removed)."""
    try:
        items = load_dataset(test_set)
        rows = read_sheet(sheet)
    except (DatasetError, ReviewSheetError) as exc:
        raise _fail(str(exc)) from exc
    result = apply_review(items, rows)
    if result.unknown_ids:
        raise _fail(f"sheet has ids not in the test set: {result.unknown_ids[:10]}")
    write_test_set(result.items, test_set)
    typer.echo(
        f"{dict(result.counts)}; removed {len(result.rejected)} rejected items; "
        f"{len(result.items)} items remain in {test_set}"
    )


@dataset_app.command("review-agreement")
def review_agreement(
    first: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    second: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
) -> None:
    """Agreement between two reviewers' sheets (percent and Cohen's kappa)."""
    try:
        result = agreement(read_sheet(first), read_sheet(second))
    except (ReviewSheetError, ValueError) as exc:
        raise _fail(str(exc)) from exc
    kappa = "n/a" if result.kappa is None else f"{result.kappa:.2f}"
    typer.echo(
        f"Items decided by both: {result.items}; agreement {result.percent:.1%}; "
        f"Cohen's kappa {kappa}"
    )
    for (a, b), count in sorted(result.confusion.items()):
        typer.echo(f"  {a:<7} / {b:<7} {count}")


FORWARD_NAME = "test_set.forward.jsonl"
BACK_NAME = "test_set.back.jsonl"


@dataset_app.command("round-trip-forward")
def round_trip_forward(
    native: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, help="Native text with licences (JSON)."),
    ],
) -> None:
    """Write the forward leg of a round trip next to NATIVE (test_set.forward.jsonl).

    One item per native stanza or paragraph, into the set's other language, with the
    previous one as context and no reference: the forward leg is translated, never scored
    (PAR-218). Regenerate it rather than editing by hand.
    """
    try:
        items = forward_items(load_native(native))
    except (RoundTripError, ValueError) as exc:
        raise _fail(str(exc)) from exc
    path = native.parent / FORWARD_NAME
    write_test_set(items, path)
    typer.echo(f"{path}: {len(items)} items, {dict(Counter(i.pair_label for i in items))}")


@dataset_app.command("round-trip-back")
def round_trip_back(
    forward_run: Annotated[
        Path, typer.Argument(exists=True, file_okay=False, help="The eval run of the forward set.")
    ],
    variant: Annotated[str, typer.Option(help="The forward run's variant whose outputs to use.")],
    test_set: Annotated[
        Path | None,
        typer.Option("--set", dir_okay=False, help="The forward set, if not at the run's path."),
    ] = None,
) -> None:
    """Write the return leg of a round trip next to the forward set (test_set.back.jsonl).

    Each forward output becomes the source of an item back into the native language, with
    the native passage as the reference. Every forward item must have an output, and the
    forward set must be the one the run translated (its sha256), or a changed passage would
    be paired with a translation of the old one. Then run eval on the back set and judge it
    with `eval-naturalness --against-reference`. Regenerate it rather than editing by hand.
    """
    manifest = read_manifest(forward_run)
    forward_path = test_set or Path(manifest["dataset"])
    if forward_path.name != FORWARD_NAME:
        raise _fail(f"{forward_run} is not a run of a {FORWARD_NAME} ({forward_path})")
    forward = list(run_items(manifest, forward_path).values())
    try:
        results = read_results(forward_run)
    except ValidationError as exc:
        raise _fail(f"{forward_run}'s results.jsonl has a line that is not a result") from exc
    try:
        items = back_items(forward, results, variant)
    except (RoundTripError, DatasetError) as exc:
        raise _fail(str(exc)) from exc
    path = forward_path.parent / BACK_NAME
    write_test_set(items, path)
    typer.echo(f"{path}: {len(items)} items, {dict(Counter(i.pair_label for i in items))}")
