"""``parlance demo seed``: fill an empty database with the data the demo uses (PAR-117).

Loads the synthetic insurance glossary and translation memory into Postgres, as
``glossary import`` and ``memory import`` do, and says which pages to open. The eval run
the demo shows is a committed write-up, so the Eval results page needs no seeding.
No model call; the talk track is ``docs/demo.md``.
"""

import typer
from sqlalchemy.exc import OperationalError, ProgrammingError

from parlance.config import PROJECT_ROOT, get_settings
from parlance.db import get_engine
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository
from parlance.translation_memory.embedder import EmbedderUnavailableError, build_embedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import PostgresTranslationMemoryRepository

GLOSSARY = PROJECT_ROOT / "data" / "glossary.csv"
TRANSLATION_MEMORY = PROJECT_ROOT / "data" / "translation_memory.csv"
REVIEW_SHEET = "data/demo/review_sheet.csv"  # uploaded in the browser, not read here
EVAL_RUN = "results/2026-12-25-demo-smoke"
ABLATION_RUN = "results/2026-11-08-ablation-oic-v0.2"

demo_app = typer.Typer(help="Prepare the 5-minute demo (docs/demo.md).", no_args_is_help=True)


@demo_app.callback()
def _demo() -> None:
    """Keeps ``seed`` a named subcommand while it is the only one."""


@demo_app.command("seed")
def seed() -> None:
    """Load the synthetic insurance glossary and translation memory into Postgres.

    Safe to run again: terms are updated in place and stored pairs are not added twice.
    Use a demo database: terms with the same ids (ins-001, ...) are overwritten.
    """
    terms = read_glossary_csv(GLOSSARY)
    terms += reverse_terms(terms)
    entries = read_memory_file(TRANSLATION_MEMORY)
    entries += reverse_entries(entries)
    try:
        embedder = build_embedder(get_settings().embedder)
        PostgresGlossaryRepository(get_engine()).upsert(terms)
        added = PostgresTranslationMemoryRepository(get_engine(), embedder).add(entries)
    except EmbedderUnavailableError as exc:
        raise _fail(str(exc)) from exc
    except OperationalError as exc:
        raise _fail(
            "cannot reach Postgres. Start it with "
            "`docker compose up -d --build postgres migrate`, then run this again."
        ) from exc
    except ProgrammingError as exc:
        raise _fail(
            "the database has no Parlance tables yet. Run "
            "`docker compose up -d --build migrate`, then run this again."
        ) from exc
    typer.echo(f"Glossary: {len(terms)} terms, both directions")
    typer.echo(
        f"Translation memory: {len(entries)} segments, both directions "
        f"({added} new, {len(entries) - added} already stored)"
    )
    typer.echo(
        "\nOpen these pages of the app (http://localhost:8000 by default):\n"
        "  /ui/translate   compare plain with full\n"
        f"  /ui/review      load {REVIEW_SHEET}\n"
        f"  /ui/results/{EVAL_RUN}/items   each mode's saved output, no API key needed\n"
        f"  /ui/results/{ABLATION_RUN}   which context feature helps\n"
        "Talk track: docs/demo.md"
    )


def _fail(message: str) -> typer.Exit:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(1)
