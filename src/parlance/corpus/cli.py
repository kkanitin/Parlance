"""``parlance dataset ...``: download sources for a public test set."""

from pathlib import Path
from typing import Annotated

import typer

from parlance.config import PROJECT_ROOT
from parlance.corpus.download import sync_files
from parlance.corpus.manifest import load_manifest, save_manifest

dataset_app = typer.Typer(help="Public test set sources.", no_args_is_help=True)

DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"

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
