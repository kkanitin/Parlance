"""The playbook's Postgres imports work on the toy `logistics` domain (PAR-119).

Needs `docker compose up` + migrations. Run with: uv run pytest -m integration"""

import pytest
from sqlalchemy import Table, delete, func, select
from typer.testing import CliRunner

from parlance.cli import app
from parlance.config import PROJECT_ROOT
from parlance.db import get_engine, glossary_term, translation_memory_segment
from tests.playbook import TOY_DOMAIN, needs_postgres, playbook_commands

pytestmark = pytest.mark.integration

TABLES = (glossary_term, translation_memory_segment)


def _count(table: Table) -> int:
    with get_engine().connect() as conn:
        return int(
            conn.execute(
                select(func.count()).select_from(table).where(table.c.domain == TOY_DOMAIN)
            ).scalar_one()
        )


def test_playbook_imports_load_the_toy_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    if any(_count(table) for table in TABLES):
        pytest.skip(f"the database already has {TOY_DOMAIN!r} rows; not touching them")
    monkeypatch.chdir(PROJECT_ROOT)
    imports = [arguments for arguments in playbook_commands() if needs_postgres(arguments)]
    assert len(imports) == 2
    try:
        for arguments in imports:
            result = CliRunner().invoke(app, arguments)
            assert result.exit_code == 0, (arguments, result.output)
        assert _count(glossary_term) == 16  # 8 terms, both directions
        assert _count(translation_memory_segment) == 12  # 6 pairs, both directions
    finally:
        with get_engine().begin() as conn:
            for table in TABLES:
                conn.execute(delete(table).where(table.c.domain == TOY_DOMAIN))
