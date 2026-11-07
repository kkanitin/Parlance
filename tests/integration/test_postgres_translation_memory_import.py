"""Needs `docker compose up` + migrations. Run with: uv run pytest -m integration"""

from pathlib import Path

import pytest
from sqlalchemy import delete, func, select
from typer.testing import CliRunner

from parlance.cli import app
from parlance.db import get_engine, translation_memory_segment

pytestmark = pytest.mark.integration

DOMAIN = "integration-test-tm-import"


def _count() -> int:
    t = translation_memory_segment.c
    with get_engine().connect() as conn:
        return int(
            conn.execute(
                select(func.count())
                .select_from(translation_memory_segment)
                .where(t.domain == DOMAIN)
            ).scalar_one()
        )


def test_import_is_idempotent_and_bidirectional(tmp_path: Path) -> None:
    path = tmp_path / "tm.csv"
    path.write_text(
        "source_lang,target_lang,domain,source_text,target_text,origin\n"
        f"en,th,{DOMAIN},The claim is paid.,จ่ายค่าสินไหมทดแทนแล้ว,synthetic\n"
        f"en,th,{DOMAIN},The policy has lapsed.,กรมธรรม์สิ้นผลบังคับแล้ว,synthetic\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    try:
        first = runner.invoke(app, ["memory", "import", str(path)])
        assert first.exit_code == 0, first.output
        assert "Imported 4 new" in first.output
        assert _count() == 4

        second = runner.invoke(app, ["memory", "import", str(path)])
        assert second.exit_code == 0, second.output
        assert "Imported 0 new" in second.output
        assert _count() == 4

        with get_engine().connect() as conn:
            row = conn.execute(
                select(translation_memory_segment).where(
                    translation_memory_segment.c.source_text == "จ่ายค่าสินไหมทดแทนแล้ว"
                )
            ).one()
        assert (row.source_lang, row.target_lang, row.embedder) == ("th", "en", "hashing-trigram")
        assert row.embedding is not None
    finally:
        with get_engine().begin() as conn:
            conn.execute(
                delete(translation_memory_segment).where(
                    translation_memory_segment.c.domain == DOMAIN
                )
            )
