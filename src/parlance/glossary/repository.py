"""Glossary storage, keyed by language pair + locale + domain."""

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from sqlalchemy import Engine, and_, distinct, or_, select
from sqlalchemy.dialects.postgresql import insert

from parlance.db import glossary_term
from parlance.models import GlossaryTerm, LangPair


class GlossaryRepository(Protocol):
    """Read/write approved terminology."""

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        """Terms for this direction and domain; none when ``domain`` is None (no domain).

        A term applies when its languages match and each locale is either
        unset (applies to every locale) or equal to the pair's locale.
        """
        ...

    def upsert(self, terms: Iterable[GlossaryTerm]) -> int:
        """Insert or replace terms by ``term_id``; return how many were written."""
        ...


@runtime_checkable
class DomainSource(Protocol):
    """A store that can list the domains it holds (glossary or translation memory)."""

    def domains(self) -> list[str]:
        """Distinct domain names with at least one entry, sorted."""
        ...


def _locale_applies(term_locale: str | None, wanted: str) -> bool:
    return term_locale is None or term_locale == wanted


class InMemoryGlossaryRepository:
    """Dict-backed repository for tests and DB-less runs."""

    def __init__(self, terms: Iterable[GlossaryTerm] = ()) -> None:
        self._terms: dict[str, GlossaryTerm] = {}
        self.upsert(terms)

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        if domain is None:
            return []
        return [
            t
            for t in self._terms.values()
            if t.source_lang == pair.source_lang
            and t.target_lang == pair.target_lang
            and t.domain == domain
            and _locale_applies(t.source_locale, pair.source_locale)
            and _locale_applies(t.target_locale, pair.target_locale)
        ]

    def domains(self) -> list[str]:
        return sorted({t.domain for t in self._terms.values()})

    def upsert(self, terms: Iterable[GlossaryTerm]) -> int:
        count = 0
        for term in terms:
            self._terms[term.term_id] = term
            count += 1
        return count


class PostgresGlossaryRepository:
    """Postgres-backed repository (table ``glossary_term``)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        if domain is None:
            return []
        t = glossary_term.c
        query = select(glossary_term).where(
            and_(
                t.source_lang == pair.source_lang,
                t.target_lang == pair.target_lang,
                t.domain == domain,
                or_(t.source_locale.is_(None), t.source_locale == pair.source_locale),
                or_(t.target_locale.is_(None), t.target_locale == pair.target_locale),
            )
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).mappings().all()
        return [GlossaryTerm.model_validate(dict(row)) for row in rows]

    def domains(self) -> list[str]:
        query = select(distinct(glossary_term.c.domain)).order_by(glossary_term.c.domain)
        with self._engine.connect() as conn:
            return list(conn.execute(query).scalars())

    def upsert(self, terms: Iterable[GlossaryTerm]) -> int:
        rows = [term.model_dump() for term in terms]
        if not rows:
            return 0
        statement = insert(glossary_term).values(rows)
        updatable = {c: statement.excluded[c] for c in rows[0] if c != "term_id"}
        statement = statement.on_conflict_do_update(index_elements=["term_id"], set_=updatable)
        with self._engine.begin() as conn:
            conn.execute(statement)
        return len(rows)
