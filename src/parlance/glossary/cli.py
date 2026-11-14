"""``parlance glossary ...``: load glossary terms into Postgres."""

from pathlib import Path
from typing import Annotated

import typer

from parlance.db import get_engine
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository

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
