"""Scorecard storage on Postgres (migration 0005). Run with: uv run pytest -m integration"""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, inspect, select

from parlance.config import PROJECT_ROOT
from parlance.db import get_engine, scorecard, scorecard_error
from parlance.scoring.storage import PostgresScorecardRepository
from tests.integration.downgrades import drops_tables
from tests.scoring_samples import SECRET_SPAN, sample_scorecard

pytestmark = pytest.mark.integration

DOMAIN = "integration-test-scoring"


def _alembic() -> Config:
    return Config(str(PROJECT_ROOT / "alembic.ini"))


@pytest.fixture
def repository() -> Iterator[PostgresScorecardRepository]:
    engine = get_engine()
    try:
        yield PostgresScorecardRepository(engine)
    finally:
        with engine.begin() as conn:
            conn.execute(delete(scorecard).where(scorecard.c.domain == DOMAIN))


@drops_tables
def test_migration_downgrades_and_upgrades_cleanly() -> None:
    engine = get_engine()
    command.downgrade(_alembic(), "0004")
    try:
        tables = inspect(engine).get_table_names()
        assert "scorecard" not in tables
        assert "scorecard_error" not in tables
    finally:
        command.upgrade(_alembic(), "head")
    inspector = inspect(engine)
    assert {"scorecard", "scorecard_error"} <= set(inspector.get_table_names())
    assert {column["name"] for column in inspector.get_columns("scorecard")} == set(
        scorecard.c.keys()
    )


def test_a_scorecard_and_its_errors_are_saved_without_text(
    repository: PostgresScorecardRepository,
) -> None:
    card = sample_scorecard().model_copy(update={"domain": DOMAIN})
    scorecard_id = repository.save(card)
    with get_engine().connect() as conn:
        row = conn.execute(select(scorecard).where(scorecard.c.id == scorecard_id)).one()
        errors = conn.execute(
            select(scorecard_error)
            .where(scorecard_error.c.scorecard_id == scorecard_id)
            .order_by(scorecard_error.c.id)
        ).all()
    assert row.overall == 0.0
    assert row.capped is True
    assert row.gate_facts is False
    assert row.gate_format is None
    assert row.terminology_consistency is None
    assert [(e.layer, e.category, e.subtype, e.severity) for e in errors] == [
        ("gate", "facts", None, "critical"),
        ("mqm", "fluency", "translationese", "minor"),
    ]
    assert SECRET_SPAN not in repr(row) + repr(errors)


def test_deleting_a_scorecard_deletes_its_errors(
    repository: PostgresScorecardRepository,
) -> None:
    scorecard_id = repository.save(sample_scorecard().model_copy(update={"domain": DOMAIN}))
    with get_engine().begin() as conn:
        conn.execute(delete(scorecard).where(scorecard.c.id == scorecard_id))
        left = conn.execute(
            select(scorecard_error).where(scorecard_error.c.scorecard_id == scorecard_id)
        ).all()
    assert left == []
