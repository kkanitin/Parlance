"""Translation memory: previously approved segment translations.

Repositories return the stored translations most similar to a source segment.
Both implementations retrieve candidates by embedding cosine similarity and
re-rank them with the same rules (`translation_memory.ranking`), so DB-less
runs score exactly like Postgres runs.
"""

import hashlib
import math
from collections.abc import Iterable
from itertools import batched
from typing import Protocol

from sqlalchemy import Engine, and_, select
from sqlalchemy.dialects.postgresql import insert

from parlance.db import translation_memory_segment
from parlance.models import LangPair, TranslationMemoryEntry, TranslationMemoryMatch
from parlance.profiles import get_profile
from parlance.translation_memory.embedder import Embedder
from parlance.translation_memory.ranking import (
    DEFAULT_CANDIDATES,
    DEFAULT_MIN_SCORE,
    Candidate,
    rerank,
)


class TranslationMemoryRepository(Protocol):
    """Look up approved translations similar to a source segment."""

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int
    ) -> list[TranslationMemoryMatch]:
        """Best matches first, at most ``limit``, none below the minimum score."""
        ...


class EmptyTranslationMemoryRepository:
    """No stored translations (used when no memory is configured)."""

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int
    ) -> list[TranslationMemoryMatch]:
        return []


def _same_direction(entry: TranslationMemoryEntry, pair: LangPair, domain: str) -> bool:
    return (
        entry.source_lang == pair.source_lang
        and entry.target_lang == pair.target_lang
        and entry.source_locale == pair.source_locale
        and entry.target_locale == pair.target_locale
        and entry.domain == domain
    )


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class InMemoryTranslationMemoryRepository:
    """List-backed repository for tests and DB-less runs (exhaustive cosine search)."""

    def __init__(
        self,
        embedder: Embedder,
        entries: Iterable[TranslationMemoryEntry] = (),
        *,
        min_score: float = DEFAULT_MIN_SCORE,
        candidates: int = DEFAULT_CANDIDATES,
    ) -> None:
        self._embedder = embedder
        self._min_score = min_score
        self._candidates = candidates
        self._entries: list[tuple[TranslationMemoryEntry, list[float]]] = []
        self.add(entries)

    def __len__(self) -> int:
        return len(self._entries)

    def add(self, entries: Iterable[TranslationMemoryEntry]) -> int:
        """Store entries; an identical entry already present is skipped."""
        known = {entry.model_dump_json() for entry, _ in self._entries}
        new = []
        for entry in entries:
            key = entry.model_dump_json()
            if key not in known:
                known.add(key)
                new.append(entry)
        vectors = self._embedder.embed([e.source_text for e in new]) if new else []
        self._entries.extend(zip(new, vectors, strict=True))
        return len(new)

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int
    ) -> list[TranslationMemoryMatch]:
        scoped = [(e, v) for e, v in self._entries if _same_direction(e, pair, domain)]
        if not scoped or limit <= 0:
            return []
        [query] = self._embedder.embed([text])
        nearest = sorted(
            (
                Candidate(e.source_text, e.target_text, _cosine(query, vector))
                for e, vector in scoped
            ),
            key=lambda c: -c.cosine,
        )[: max(self._candidates, limit)]
        return rerank(
            text,
            nearest,
            get_profile(pair.source_lang),
            limit=limit,
            min_score=self._min_score,
        )


EMBED_BATCH_SIZE = 64


def content_hash(entry: TranslationMemoryEntry, embedder_name: str) -> str:
    """Identity of a stored row: direction, domain, both texts and the embedder."""
    fields = (
        entry.source_lang,
        entry.target_lang,
        entry.source_locale,
        entry.target_locale,
        entry.domain,
        entry.source_text,
        entry.target_text,
        embedder_name,
    )
    return hashlib.sha256("\x1f".join(fields).encode()).hexdigest()


class PostgresTranslationMemoryRepository:
    """Postgres + pgvector repository (table ``translation_memory_segment``).

    One query per segment: filter by language pair, locale, domain and embedder,
    then ``ORDER BY embedding <=> :query LIMIT :candidates`` on the HNSW index.
    """

    def __init__(
        self,
        engine: Engine,
        embedder: Embedder,
        *,
        min_score: float = DEFAULT_MIN_SCORE,
        candidates: int = DEFAULT_CANDIDATES,
    ) -> None:
        self._engine = engine
        self._embedder = embedder
        self._min_score = min_score
        self._candidates = candidates

    def add(self, entries: Iterable[TranslationMemoryEntry]) -> int:
        """Embed and insert entries in batches; return how many rows were new.

        Rows already stored (same content hash) are skipped, so re-importing a
        file is a no-op. The origin of an existing row is not changed.
        """
        written = 0
        for batch in batched(entries, EMBED_BATCH_SIZE):
            vectors = self._embedder.embed([e.source_text for e in batch])
            rows = [
                entry.model_dump()
                | {
                    "embedding": vector,
                    "embedder": self._embedder.name,
                    "content_hash": content_hash(entry, self._embedder.name),
                }
                for entry, vector in zip(batch, vectors, strict=True)
            ]
            statement = (
                insert(translation_memory_segment)
                .values(rows)
                .on_conflict_do_nothing(index_elements=["content_hash"])
                .returning(translation_memory_segment.c.id)
            )
            with self._engine.begin() as conn:
                written += len(conn.execute(statement).all())
        return written

    def search(
        self, pair: LangPair, domain: str, text: str, limit: int
    ) -> list[TranslationMemoryMatch]:
        if limit <= 0:
            return []
        [query_vector] = self._embedder.embed([text])
        t = translation_memory_segment.c
        distance = t.embedding.cosine_distance(query_vector)
        query = (
            select(t.source_text, t.target_text, distance.label("distance"))
            .where(
                and_(
                    t.source_lang == pair.source_lang,
                    t.target_lang == pair.target_lang,
                    t.source_locale == pair.source_locale,
                    t.target_locale == pair.target_locale,
                    t.domain == domain,
                    t.embedder == self._embedder.name,
                    t.embedding.is_not(None),
                )
            )
            .order_by(distance)
            .limit(max(self._candidates, limit))
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).all()
        candidates = [Candidate(r.source_text, r.target_text, 1.0 - r.distance) for r in rows]
        return rerank(
            text,
            candidates,
            get_profile(pair.source_lang),
            limit=limit,
            min_score=self._min_score,
        )
