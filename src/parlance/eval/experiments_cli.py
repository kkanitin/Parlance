"""``parlance experiments ...``: record scored eval runs in Postgres and compare them (PAR-201)."""

from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.exc import DataError, SQLAlchemyError

from parlance.db import get_engine
from parlance.eval.experiments import (
    AmbiguousVariantError,
    ExperimentRecord,
    ExperimentRepository,
    PostgresExperimentRepository,
    experiment_records,
    pick,
    render_list,
    render_show,
    split_reference,
)
from parlance.eval.scorecard import SCORECARD_NAME, load_scorecard
from parlance.eval.scoring_cli import fail, read_manifest
from parlance.eval.speed import run_speed

experiments_app = typer.Typer(
    help="Record scored eval runs in Postgres and compare their configurations and results.",
    no_args_is_help=True,
)


def build_repository() -> ExperimentRepository:
    """The Postgres experiment store (tests replace this)."""
    return PostgresExperimentRepository(get_engine())


def _database_down(exc: SQLAlchemyError) -> typer.Exit:
    return fail(f"database unavailable ({type(exc).__name__}); is Postgres running?", code=2)


@experiments_app.command("record")
def record(
    run_dir: Annotated[
        Path, typer.Argument(exists=True, file_okay=False, help="A run scored with eval-score.")
    ],
) -> None:
    """Store a scored run's configuration, scorecard summary and speed, one row per variant.

    Speed comes from the run's speed.json, else from its results.jsonl; a run with neither
    is recorded without it, and one made with --share-answers without its times. Recording
    again replaces the run's earlier rows. No text is stored.
    """
    if not (run_dir / SCORECARD_NAME).is_file():
        raise fail(f"no {SCORECARD_NAME} in {run_dir}; run `parlance eval-score {run_dir}` first")
    manifest = read_manifest(run_dir)
    speed = run_speed(run_dir, manifest)  # speed.json, else rebuilt from results.jsonl
    records = experiment_records(run_dir, manifest, load_scorecard(run_dir), speed)
    repository = build_repository()
    try:
        for item in records:
            repository.save(item)
    except DataError as exc:  # the database is up: a value does not fit its column
        raise fail(f"the database refused {item.label}: {exc.orig}", code=2) from exc
    except SQLAlchemyError as exc:
        raise _database_down(exc) from exc
    for item in records:
        typer.echo(f"Recorded {item.label}")
    if speed is not None and speed.share_answers:
        typer.echo("Times left out: the run shared answers (--share-answers), which take none.")


@experiments_app.command("list")
def list_experiments() -> None:
    """Every recorded experiment and direction, oldest first."""
    try:
        records = build_repository().all()
    except SQLAlchemyError as exc:
        raise _database_down(exc) from exc
    typer.echo(render_list(records) if records else "No experiments recorded yet.")


def _find(repository: ExperimentRepository, reference: str) -> ExperimentRecord:
    run_id, _ = split_reference(reference)
    records = repository.find(run_id)
    if not records:
        raise fail(f"no recorded experiment for run {run_id}")
    try:
        return pick(records, reference)
    except AmbiguousVariantError as exc:
        raise fail(str(exc), code=2) from exc


@experiments_app.command("show")
def show(
    first: Annotated[str, typer.Argument(help="RUN or RUN:variant")],
    second: Annotated[str, typer.Argument(help="RUN or RUN:variant")],
) -> None:
    """Two experiments side by side: what changed, and their results per direction."""
    repository = build_repository()
    try:
        a, b = _find(repository, first), _find(repository, second)
    except SQLAlchemyError as exc:
        raise _database_down(exc) from exc
    typer.echo(render_show(a, b))
