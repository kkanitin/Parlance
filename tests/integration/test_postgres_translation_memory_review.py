"""Reviewed write-back on Postgres (migration 0004). Run with: uv run pytest -m integration"""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, select

from parlance.db import get_engine, translation_memory_segment
from parlance.models import LangPair, ReviewDecision, TranslationMemoryEntry
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import PostgresTranslationMemoryRepository
from parlance.translation_memory.review import write_reviews

pytestmark = pytest.mark.integration

DOMAIN = "integration-test-review"
GRACE_EN = "If the premium is not paid within the grace period, the policy lapses."
GRACE_TH = "หากไม่ชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผัน กรมธรรม์จะสิ้นผลบังคับ"
MACHINE_TH = "ถ้าไม่จ่ายเบี้ยในช่วงผ่อนผัน กรมธรรม์จะหมดอายุ"
FIRST = datetime(2026, 11, 8, 9, 0, tzinfo=UTC)
SECOND = datetime(2026, 11, 8, 10, 0, tzinfo=UTC)


@pytest.fixture
def repository() -> Iterator[PostgresTranslationMemoryRepository]:
    engine = get_engine()
    try:
        yield PostgresTranslationMemoryRepository(engine, HashingEmbedder())
    finally:
        t = translation_memory_segment.c
        with engine.begin() as conn:
            conn.execute(delete(translation_memory_segment).where(t.domain == DOMAIN))


def _decision(**overrides: object) -> ReviewDecision:
    values: dict[str, object] = {
        "action": "approve",
        "source_text": GRACE_EN,
        "machine_output": MACHINE_TH,
        "source_lang": "en",
        "target_lang": "th",
        "domain": DOMAIN,
        "reviewer": "reviewer-a",
        "request_id": "run-1",
    }
    return ReviewDecision.model_validate(values | overrides)


def _rows() -> list[dict[str, object]]:
    t = translation_memory_segment.c
    query = (
        select(
            t.origin,
            t.target_text,
            t.reviewer,
            t.reviewed_at,
            t.review_action,
            t.machine_output,
            t.review_request_id,
        )
        .where(t.domain == DOMAIN)
        .order_by(t.id)
    )
    with get_engine().connect() as conn:
        return [dict(row._mapping) for row in conn.execute(query)]


def test_review_is_written_then_updated_in_place(
    repository: PostgresTranslationMemoryRepository, en_th: LangPair
) -> None:
    [first] = write_reviews(repository, [_decision()], clock=lambda: FIRST)
    assert first.status == "written"
    corrected = _decision(action="correct", target_text=GRACE_TH, reviewer="reviewer-b")
    [second] = write_reviews(repository, [corrected], clock=lambda: SECOND)
    assert second.status == "updated"

    assert _rows() == [
        {
            "origin": "reviewed",
            "target_text": GRACE_TH,
            "reviewer": "reviewer-b",
            "reviewed_at": SECOND,
            "review_action": "corrected",
            "machine_output": MACHINE_TH,
            "review_request_id": "run-1",
        }
    ]
    [match] = repository.search(en_th, DOMAIN, GRACE_EN, limit=3)
    assert (match.target_text, match.score) == (GRACE_TH, 1.0)


def test_same_segment_twice_in_one_batch(repository: PostgresTranslationMemoryRepository) -> None:
    outcomes = write_reviews(
        repository,
        [_decision(), _decision(action="correct", target_text=GRACE_TH)],
        clock=lambda: FIRST,
    )
    assert [o.status for o in outcomes] == ["written", "updated"]
    assert [r["target_text"] for r in _rows()] == [GRACE_TH]


def test_review_of_an_imported_pair_does_not_collide_and_supersedes_it(
    repository: PostgresTranslationMemoryRepository, en_th: LangPair
) -> None:
    imported = TranslationMemoryEntry(
        source_lang="en",
        target_lang="th",
        source_locale="en-GB",
        target_locale="th-TH",
        domain=DOMAIN,
        source_text=GRACE_EN,
        target_text=MACHINE_TH,
        origin="public",
    )
    assert repository.add([imported]) == 1
    [approved] = write_reviews(repository, [_decision()], clock=lambda: FIRST)
    assert approved.status == "written"  # same texts as the imported row, separate row
    write_reviews(
        repository, [_decision(action="correct", target_text=GRACE_TH)], clock=lambda: SECOND
    )

    assert [(r["origin"], r["target_text"]) for r in _rows()] == [
        ("public", MACHINE_TH),
        ("reviewed", GRACE_TH),
    ]
    assert [m.target_text for m in repository.search(en_th, DOMAIN, GRACE_EN, 3)] == [GRACE_TH]
    assert repository.add([imported]) == 0  # re-import stays idempotent
