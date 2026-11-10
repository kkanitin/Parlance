"""Needs `docker compose up` + migrations. Run with: uv run pytest -m integration"""

import pytest
from sqlalchemy import delete

from parlance.db import get_engine, glossary_term
from parlance.glossary.repository import PostgresGlossaryRepository
from parlance.models import GlossaryTerm, LangPair

pytestmark = pytest.mark.integration


def test_upsert_is_idempotent_and_filters(en_th: LangPair) -> None:
    engine = get_engine()
    repo = PostgresGlossaryRepository(engine)
    term = GlossaryTerm(
        term_id="it-001",
        source_lang="en",
        target_lang="th",
        target_locale="th-TH",
        domain="integration-test",
        source_term="premium",
        target_term="เบี้ยประกันภัย",
        forbidden_variants=["พรีเมียม"],
    )
    try:
        assert repo.upsert([term]) == 1
        assert repo.upsert([term.model_copy(update={"notes": "updated"})]) == 1
        [stored] = repo.terms_for(en_th, "integration-test")
        assert stored.notes == "updated"
        assert stored.forbidden_variants == ["พรีเมียม"]
    finally:
        with engine.begin() as conn:
            conn.execute(delete(glossary_term).where(glossary_term.c.domain == "integration-test"))


def test_domains_lists_each_domain_once() -> None:
    engine = get_engine()
    repo = PostgresGlossaryRepository(engine)
    base = GlossaryTerm(
        term_id="it-dom-001",
        source_lang="en",
        target_lang="th",
        domain="integration-test-a",
        source_term="premium",
        target_term="เบี้ยประกันภัย",
    )
    terms = [
        base,
        base.model_copy(update={"term_id": "it-dom-002", "source_term": "policy"}),
        base.model_copy(update={"term_id": "it-dom-003", "domain": "integration-test-b"}),
    ]
    try:
        repo.upsert(terms)
        domains = repo.domains()
        assert domains == sorted(domains)
        assert [d for d in domains if d.startswith("integration-test-")] == [
            "integration-test-a",
            "integration-test-b",
        ]
    finally:
        with engine.begin() as conn:
            conn.execute(delete(glossary_term).where(glossary_term.c.term_id.startswith("it-dom-")))
