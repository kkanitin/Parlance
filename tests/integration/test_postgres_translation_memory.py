"""Needs `docker compose up` + migrations. Run with: uv run pytest -m integration"""

from collections.abc import Iterator

import pytest
from sqlalchemy import delete, insert

from parlance.db import get_engine, translation_memory_segment
from parlance.models import LangPair
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import PostgresTranslationMemoryRepository

pytestmark = pytest.mark.integration

DOMAIN = "integration-test-tm"
GRACE = "If the premium is not paid within the grace period, the policy lapses."
FIRE = "The insurer shall indemnify the insured for loss caused by flood."


@pytest.fixture
def seeded() -> Iterator[None]:
    engine = get_engine()
    embedder = HashingEmbedder()
    rows = [
        ("en", "th", "en-GB", "th-TH", DOMAIN, GRACE, "กรมธรรม์สิ้นผลบังคับ", embedder.name),
        ("en", "th", "en-GB", "th-TH", DOMAIN, FIRE, "อุทกภัย", embedder.name),
        ("en", "th", "en-GB", "th-TH", DOMAIN, "Office closed on holidays.", "ปิด", embedder.name),
        ("en", "th", "en-GB", "th-TH", "other-domain", GRACE, "ผิดโดเมน", embedder.name),
        ("th", "en", "th-TH", "en-GB", DOMAIN, GRACE, "wrong direction", embedder.name),
        ("en", "th", "en-GB", "th-TH", DOMAIN, GRACE, "other embedder", "some-other-model"),
    ]
    keys = (
        "source_lang",
        "target_lang",
        "source_locale",
        "target_locale",
        "domain",
        "source_text",
        "target_text",
        "embedder",
    )
    values = [dict(zip(keys, row, strict=True)) | {"origin": "synthetic"} for row in rows]
    vectors = embedder.embed([v["source_text"] for v in values])
    with engine.begin() as conn:
        conn.execute(
            insert(translation_memory_segment),
            [v | {"embedding": vec} for v, vec in zip(values, vectors, strict=True)],
        )
    try:
        yield
    finally:
        t = translation_memory_segment.c
        with engine.begin() as conn:
            conn.execute(
                delete(translation_memory_segment).where(t.domain.in_([DOMAIN, "other-domain"]))
            )


@pytest.mark.usefixtures("seeded")
def test_search_ranks_exact_first_and_filters(en_th: LangPair) -> None:
    repository = PostgresTranslationMemoryRepository(get_engine(), HashingEmbedder())
    matches = repository.search(en_th, DOMAIN, GRACE, limit=3)
    assert [m.target_text for m in matches] == ["กรมธรรม์สิ้นผลบังคับ"]
    assert matches[0].score == 1.0

    similar = repository.search(
        en_th, DOMAIN, "The insurer shall indemnify the insured for loss caused by fire.", 3
    )
    assert [m.source_text for m in similar] == [FIRE]


@pytest.mark.usefixtures("seeded")
def test_search_respects_direction(th_en: LangPair) -> None:
    repository = PostgresTranslationMemoryRepository(get_engine(), HashingEmbedder())
    [match] = repository.search(th_en, DOMAIN, GRACE, limit=3)
    assert match.target_text == "wrong direction"


@pytest.mark.usefixtures("seeded")
def test_search_excludes_leaked_entries_and_snapshot_counts_rows(en_th: LangPair) -> None:
    repository = PostgresTranslationMemoryRepository(get_engine(), HashingEmbedder())
    assert repository.search(en_th, DOMAIN, GRACE, 3, exclude=[GRACE, "reference"]) == []
    by_reference = repository.search(en_th, DOMAIN, GRACE, 3, exclude=["กรมธรรม์สิ้นผลบังคับ"])
    assert by_reference == []
    snapshot = repository.snapshot()
    assert snapshot["embedder"] == "hashing-trigram"
    assert isinstance(snapshot["rows"], int)
    assert snapshot["rows"] >= 5


@pytest.mark.usefixtures("seeded")
def test_domains_lists_domains_for_this_embedder() -> None:
    repo = PostgresTranslationMemoryRepository(get_engine(), HashingEmbedder())
    domains = repo.domains()
    assert domains == sorted(domains)
    assert {DOMAIN, "other-domain"} <= set(domains)
    assert len(domains) == len(set(domains))
