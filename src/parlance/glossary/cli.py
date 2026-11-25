"""``parlance glossary ...``: load glossary terms into Postgres, propose new ones."""

from pathlib import Path
from typing import Annotated

import typer

from parlance.db import get_engine
from parlance.glossary.candidates import select_candidates, select_pairs, write_candidates_csv
from parlance.glossary.extraction import ExtractionOptions, extract_candidates
from parlance.glossary.extraction_eval import LabelError, measure, render_tables, write_results
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository
from parlance.profiles import UnknownLanguageError, get_profile
from parlance.translation_memory.importer import TranslationMemoryImportError, read_memory_file

glossary_app = typer.Typer(help="Manage glossaries.", no_args_is_help=True)


@glossary_app.command("import")
def glossary_import(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Glossary CSV file.")],
    bidirectional: Annotated[
        bool,
        typer.Option(
            "--bidirectional/--one-way",
            help="Also store each term in the reverse direction (default).",
        ),
    ] = True,
) -> None:
    """Load (upsert) glossary terms from a CSV file into Postgres.

    Rows are one-directional in the CSV; by default each is also stored reversed
    (without forbidden variants, which are target-language strings).
    """
    try:
        terms = read_glossary_csv(path)
    except GlossaryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if bidirectional:
        terms += reverse_terms(terms)
    written = PostgresGlossaryRepository(get_engine()).upsert(terms)
    typer.echo(f"Imported {written} glossary terms from {path}")


def _fail(message: str) -> typer.Exit:
    typer.secho(message, fg=typer.colors.RED, err=True)
    return typer.Exit(1)


@glossary_app.command("extract")
def glossary_extract(
    pairs_file: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            help="Approved pairs in the translation memory format (.csv or .jsonl).",
        ),
    ],
    source_lang: Annotated[str, typer.Option("--from", help="Source language.")],
    target_lang: Annotated[str, typer.Option("--to", help="Target language.")],
    domain: Annotated[str, typer.Option(help="Domain of the pairs and of the new terms.")],
    glossary_csv: Annotated[
        Path | None,
        typer.Option(
            "--glossary-csv",
            exists=True,
            dir_okay=False,
            help="Existing glossary: its terms are skipped, a different target is a "
            "conflict, and new term_ids continue after its numbers.",
        ),
    ] = None,
    out: Annotated[Path, typer.Option("--out", help="Candidates CSV to write.")] = Path(
        "candidates.csv"
    ),
    min_count: Annotated[
        int, typer.Option(min=1, help="Pairs a term pair must occur in together.")
    ] = ExtractionOptions().min_count,
    limit: Annotated[int, typer.Option(min=1, help="Most candidates written.")] = 200,
    id_prefix: Annotated[
        str | None, typer.Option(help="term_id prefix (default: the domain).")
    ] = None,
    force: Annotated[bool, typer.Option(help="Overwrite --out if it exists.")] = False,
) -> None:
    """Propose glossary terms from approved translations, for a person to review.

    Offline: reads files only, no database and no model call. Writes a glossary CSV
    with an empty `decision` column and evidence per row; mark each row `accept` or
    `reject`, then load it with `parlance glossary import` (only accepted rows are
    stored; a file with an undecided row is refused).
    """
    domain = domain.strip()
    if not domain:
        raise _fail("--domain is required: glossary terms belong to a domain")
    if out.exists() and not force:
        raise _fail(f"{out} exists; pass --force to overwrite it (a reviewed file would be lost)")
    try:
        source, target = get_profile(source_lang.lower()), get_profile(target_lang.lower())
        entries = read_memory_file(pairs_file)
        glossary = read_glossary_csv(glossary_csv) if glossary_csv is not None else []
    except (UnknownLanguageError, TranslationMemoryImportError, GlossaryImportError) as exc:
        raise _fail(str(exc)) from exc

    selected = select_pairs(entries, source.code, target.code, domain)
    typer.echo(
        f"Read {len(selected.pairs)} {source.code}->{target.code} pairs in domain {domain!r} "
        f"({selected.flipped} flipped from {target.code}->{source.code}); "
        f"left out {selected.left_out} rows of another language pair or domain."
    )
    if not selected.pairs:
        raise _fail("No pairs to extract from.")

    candidates = extract_candidates(
        selected.pairs, source, target, ExtractionOptions(min_count=min_count)
    )
    selection = select_candidates(
        candidates,
        glossary,
        source=source,
        target=target,
        domain=domain,
        id_prefix=id_prefix or domain,
        limit=limit,
    )
    write_candidates_csv(
        out, selection.rows, source_lang=source.code, target_lang=target.code, domain=domain
    )
    typer.echo(
        f"Wrote {len(selection.rows)} candidates to {out} "
        f"({selection.skipped} skipped as already in the glossary, "
        f"{selection.conflicts} conflicts with it). "
        "Mark each row's decision accept or reject, then run: parlance glossary import "
        f"{out}"
    )


@glossary_app.command("measure-extraction")
def glossary_measure_extraction(
    out: Annotated[Path, typer.Option("--out", help="Results directory (writes results.json).")],
    labels: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Labels of the top v0.2 en->th candidates, for precision.",
        ),
    ] = None,
    data_root: Annotated[
        Path, typer.Option(help="Folder holding the public dataset versions.")
    ] = Path("data/public"),
) -> None:
    """Measure extraction recall on the public glossaries (and labelled precision).

    Offline and deterministic (PAR-70); docs/results.md has the committed run.
    """
    try:
        results = measure(data_root, labels)
    except LabelError as exc:
        raise _fail(str(exc)) from exc
    path = write_results(results, out)
    typer.echo(render_tables(results), nl=False)
    typer.echo(f"Wrote {path}")
