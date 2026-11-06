"""Parlance command-line interface."""

from pathlib import Path
from typing import Annotated

import typer

from parlance.db import get_engine
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository

app = typer.Typer(help="Context-aware translation for regulated industries.", no_args_is_help=True)
glossary_app = typer.Typer(help="Manage glossaries.", no_args_is_help=True)
app.add_typer(glossary_app, name="glossary")


@glossary_app.command("import")
def glossary_import(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Glossary CSV file.")],
    bidirectional: Annotated[
        bool, typer.Option(help="Also store each term in the reverse direction.")
    ] = False,
) -> None:
    """Load (upsert) glossary terms from a CSV file into Postgres."""
    try:
        terms = read_glossary_csv(path)
    except GlossaryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if bidirectional:
        terms += reverse_terms(terms)
    written = PostgresGlossaryRepository(get_engine()).upsert(terms)
    typer.echo(f"Imported {written} glossary terms from {path}")


if __name__ == "__main__":
    app()
