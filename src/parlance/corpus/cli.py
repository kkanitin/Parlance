"""``parlance dataset ...``: download sources and build a public test set."""

import json
from pathlib import Path
from typing import Annotated

import typer

from parlance.config import PROJECT_ROOT
from parlance.corpus.build import build_corpus, write_memory_csv, write_test_set
from parlance.corpus.download import sync_files
from parlance.corpus.manifest import load_manifest, save_manifest
from parlance.eval.dataset import label_problems
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.models import GlossaryTerm

dataset_app = typer.Typer(help="Build public test sets.", no_args_is_help=True)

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
def build(manifest_path: ManifestArgument, raw_dir: RawDirOption = DEFAULT_RAW_DIR) -> None:
    """Align the documents and write the test set, translation memory and build report.

    Outputs go next to the manifest; the glossary is read from glossary.csv there.
    """
    manifest = load_manifest(manifest_path)
    out_dir = manifest_path.parent
    glossary = _glossary(out_dir / GLOSSARY_NAME)
    try:
        result = build_corpus(manifest, raw_dir, glossary)
    except (FileNotFoundError, ValueError) as exc:
        raise _fail(str(exc)) from exc
    write_test_set(result.items, out_dir / TEST_SET_NAME)
    write_memory_csv(result.memory_rows, out_dir / MEMORY_NAME)
    summary = result.summary()
    (out_dir / REPORT_NAME).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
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
