"""Experiment records on Postgres (migrations 0006-0011). Run with: uv run pytest -m integration"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, inspect, select

from parlance.config import PROJECT_ROOT
from parlance.db import (
    experiment,
    experiment_naturalness,
    experiment_score,
    experiment_speed,
    get_engine,
)
from parlance.eval.experiments import PostgresExperimentRepository, experiment_records
from parlance.eval.naturalness import (
    ItemNaturalness,
    NaturalnessReport,
    SideSpec,
    now,
    summarize,
    write_report,
    write_rows,
)
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import load_scorecard
from parlance.eval.scoring_cli import read_manifest
from parlance.eval.speed import run_speed
from parlance.pipeline.modes import FEATURE_NAMES
from tests.eval_runs import eval_run, score
from tests.integration.downgrades import drops_tables

pytestmark = pytest.mark.integration


def _alembic() -> Config:
    return Config(str(PROJECT_ROOT / "alembic.ini"))


@pytest.fixture
def repository() -> Iterator[PostgresExperimentRepository]:
    engine = get_engine()
    try:
        yield PostgresExperimentRepository(engine)
    finally:
        with engine.begin() as conn:
            conn.execute(delete(experiment).where(experiment.c.run_id.like("integration-%")))


@drops_tables
def test_migration_downgrades_and_upgrades_cleanly() -> None:
    engine = get_engine()
    command.downgrade(_alembic(), "0005")
    try:
        tables = inspect(engine).get_table_names()
        assert "experiment" not in tables
        assert "experiment_score" not in tables
    finally:
        command.upgrade(_alembic(), "head")
    inspector = inspect(engine)
    assert {"experiment", "experiment_score", "experiment_speed", "experiment_naturalness"} <= set(
        inspector.get_table_names()
    )
    for table in (experiment, experiment_score, experiment_speed, experiment_naturalness):
        columns = {column["name"] for column in inspector.get_columns(table.name)}
        assert columns == set(table.c.keys())


@drops_tables
def test_the_speed_migration_downgrades_to_the_judge_cost_named_cost_usd() -> None:
    engine = get_engine()
    command.downgrade(_alembic(), "0007")
    try:
        inspector = inspect(engine)
        assert "experiment_speed" not in inspector.get_table_names()
        scores = {column["name"] for column in inspector.get_columns("experiment_score")}
        assert "cost_usd" in scores
        assert "judge_cost_usd" not in scores
        columns = {column["name"] for column in inspector.get_columns("experiment")}
        assert not {"concurrency", "measured_on"} & columns
    finally:
        command.upgrade(_alembic(), "head")


@drops_tables
def test_the_naturalness_migration_downgrades_to_no_naturalness_table() -> None:
    command.downgrade(_alembic(), "0008")
    try:
        assert "experiment_naturalness" not in inspect(get_engine()).get_table_names()
    finally:
        command.upgrade(_alembic(), "head")


@drops_tables
def test_the_naturalize_stage_migration_downgrades_to_no_naturalize_column() -> None:
    command.downgrade(_alembic(), "0009")
    try:
        columns = {c["name"] for c in inspect(get_engine()).get_columns("experiment_speed")}
        assert "naturalize_ms_per_segment" not in columns
        assert "refine_ms_per_segment" in columns
    finally:
        command.upgrade(_alembic(), "head")


@drops_tables
def test_the_label_migration_downgrades_to_128_characters() -> None:
    def lengths() -> set[int]:
        columns = inspect(get_engine()).get_columns("experiment")
        return {c["type"].length for c in columns if c["name"] in ("variant", "features")}  # type: ignore[attr-defined]

    assert lengths() == {256}
    command.downgrade(_alembic(), "0010")
    try:
        assert lengths() == {128}
    finally:
        command.upgrade(_alembic(), "head")


def test_a_label_with_every_feature_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repository: PostgresExperimentRepository
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch, modes="glossary")
    score(run_dir, monkeypatch)
    manifest = read_manifest(run_dir)
    [record] = experiment_records(
        run_dir, manifest, load_scorecard(run_dir), run_speed(run_dir, manifest)
    )
    features = "+".join(FEATURE_NAMES)
    changes = {
        "run_id": f"integration-{run_dir.name}",
        "variant": f"llm[{features}]@anthropic/claude-sonnet-5-5",
        "features": features,
    }
    long = record.model_copy(update={"experiment": record.experiment.model_copy(update=changes)})
    repository.save(long)
    [stored] = repository.find(changes["run_id"])
    assert stored.experiment == long.experiment


def _naturalness(run_dir: Path, variant: str) -> None:
    """A naturalness report against the reference, as `eval-naturalness` writes it."""
    rows = [
        ItemNaturalness(item_id=f"i{n}", pair=pair, repeats=3, judged=3, a_wins=2, ties=1)
        for n in range(5)
        for pair in ("en->th", "th->en")
    ]
    report = NaturalnessReport(
        a=SideSpec(),
        b=SideSpec(run_id=run_dir.name, variant=variant),
        dataset_sha256="0" * 64,
        genre="song lyrics",
        judge_model="anthropic/claude-opus-5-5",
        judge_template="naturalness.v1@00000000",
        repeats=3,
        seed=1,
        significance={},
        created_at=now(),
        summaries=summarize(rows),
    )
    write_rows(run_dir, variant, report.a, report.layout, rows)
    write_report(run_dir, report)


def test_a_scored_fixture_run_is_recorded_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repository: PostgresExperimentRepository
) -> None:
    run_dir = eval_run(tmp_path, monkeypatch)
    score(run_dir, monkeypatch)
    # The record's run id is the manifest's, so the fixture's cleanup finds it by prefix.
    manifest = read_manifest(run_dir)
    manifest["run_id"] = test_run_id = f"integration-{run_dir.name}"
    _naturalness(run_dir, "glossary")
    records = experiment_records(
        run_dir, manifest, load_scorecard(run_dir), run_speed(run_dir, manifest)
    )
    assert all(record.speed for record in records)
    assert {len(r.naturalness) for r in records} == {0, 2}  # only the judged variant
    for record in records:
        repository.save(record)
    repository.save(records[0])  # recording again replaces the row

    read = repository.find(test_run_id)
    assert len(read) == len(records)
    by_variant = {r.experiment.variant: r for r in read}
    for record in records:
        stored = by_variant[record.experiment.variant]
        assert stored.experiment == record.experiment
        assert stored.scores == sorted(record.scores, key=lambda s: s.pair)
        assert stored.speed == record.speed
        assert stored.naturalness == record.naturalness
        assert stored.id is not None
        assert stored.recorded_at is not None

    with get_engine().connect() as conn:
        rows = conn.execute(
            select(experiment, experiment_score)
            .join(experiment_score, experiment_score.c.experiment_id == experiment.c.id)
            .where(experiment.c.run_id == test_run_id)
        ).all()
        speed_rows = conn.execute(
            select(experiment_speed)
            .join(experiment, experiment_speed.c.experiment_id == experiment.c.id)
            .where(experiment.c.run_id == test_run_id)
        ).all()
    assert speed_rows
    stored_text = repr(rows) + repr(speed_rows)
    for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines():
        result = ItemResult.model_validate_json(line)
        for text in (result.source, result.reference, result.hypothesis or ""):
            assert text not in stored_text
