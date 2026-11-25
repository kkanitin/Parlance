"""Fact check commands (PAR-156)."""

from pathlib import Path
from typing import Annotated

import typer

from parlance.fact_check.measurement import LabelError, measure, render_tables, write_results


def evaluate_facts(
    out: Annotated[Path, typer.Option("--out", help="Results directory (writes results.json).")],
    labels: Annotated[
        Path,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Labels of every flagged reference (false-positive or reference-error).",
        ),
    ],
    data_root: Annotated[
        Path, typer.Option(help="Folder holding the public dataset versions.")
    ] = Path("data/public"),
) -> None:
    """Fact check false positives on the public references, and seeded errors caught.

    Offline and deterministic (PAR-159); docs/results.md has the committed run.
    """
    try:
        results = measure(data_root, labels)
    except LabelError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    path = write_results(results, out)
    typer.echo(render_tables(results), nl=False)
    typer.echo(f"Wrote {path}")
