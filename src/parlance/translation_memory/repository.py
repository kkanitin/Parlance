"""Translation memory: previously approved segment translations.

Repositories return the stored translations most similar to a source segment.
Both implementations retrieve candidates by embedding cosine similarity and
re-rank them with the same rules (`translation_memory.ranking`), so DB-less
runs score exactly like Postgres runs.

Reviewed translations (origin ``reviewed``) are written with `save_reviewed`, an
upsert keyed on `review_key`: reviewing the same source segment again replaces
the stored target text and provenance instead of adding a second row.
"""

import hashlib
import math
import operator
import threading
from collections.abc import Iterable, Sequence
from itertools import batched
from typing import Any, Literal, NamedTuple, Protocol

from sqlalchemy import Engine, and_, distinct, literal_column, select
from sqlalchemy.dialects.postgresql import insert

from parlance.db import translation_memory_segment
from parlance.models import LangPair, TranslationMemoryEntry, TranslationMemoryMatch
from parlance.profiles import get_profile
from parlance.translation_memory.embedder import Embedder
from parlance.translation_memory.ranking import (
    DEFAULT_CANDIDATES,
    DEFAULT_MIN_SCORE,
    Candidate,
    Exclusion,
    rerank,
)


class TranslationMemoryRepository(Protocol):
    """Look up approved translations similar to a source segment."""

    def search(
        self,
        pair: LangPair,
        domain: str,
        text: str,
        limit: int,
        *,
        exclude: Sequence[str] = (),
    ) -> list[TranslationMemoryMatch]:
        """Best matches first, at most ``limit``, none below the minimum score.

        Entries whose source text occurs in an ``exclude`` text, or whose target
        text does, are skipped before the limit is applied (leakage guard).
        """
        ...

    def snapshot(self) -> dict[str, object]:
        """Row count, content hash and embedder, recorded in eval manifests."""
        ...


# What `save_reviewed` did with one entry: stored a new row, or replaced the
# previous review of the same source segment.
WriteStatus = Literal["written", "updated"]


class WritableTranslationMemoryRepository(TranslationMemoryRepository, Protocol):
    """A repository that reviewed translations can be written back to."""

    def save_reviewed(self, entries: Sequence[TranslationMemoryEntry]) -> list[WriteStatus]:
        """Upsert reviewed entries by `review_key`; one status per entry, in order.

        Raises ``ValueError`` for an entry whose origin is not ``reviewed``.
        """
        ...


def _require_reviewed(entries: Sequence[TranslationMemoryEntry]) -> None:
    for entry in entries:
        if entry.origin != "reviewed":
            raise ValueError(f"save_reviewed takes reviewed entries only, got {entry.origin!r}")


class EmptyTranslationMemoryRepository:
    """No stored translations (used when no memory is configured)."""

    def search(
        self,
        pair: LangPair,
        domain: str,
        text: str,
        limit: int,
        *,
        exclude: Sequence[str] = (),
    ) -> list[TranslationMemoryMatch]:
        return []

    def snapshot(self) -> dict[str, object]:
        return {"rows": 0, "sha256": None, "embedder": None}

    def domains(self) -> list[str]:
        return []


def _snapshot(hashes: Iterable[str], rows: int, embedder: str) -> dict[str, object]:
    digest = hashlib.sha256("\n".join(sorted(hashes)).encode()).hexdigest()
    return {"rows": rows, "sha256": digest, "embedder": embedder}


def _exclusion(pair: LangPair, exclude: Sequence[str]) -> Exclusion | None:
    if not exclude:
        return None
    return Exclusion(exclude, get_profile(pair.source_lang), get_profile(pair.target_lang))


def _same_direction(entry: TranslationMemoryEntry, pair: LangPair, domain: str) -> bool:
    return (
        entry.source_lang == pair.source_lang
        and entry.target_lang == pair.target_lang
        and entry.source_locale == pair.source_locale
        and entry.target_locale == pair.target_locale
        and entry.domain == domain
    )


class _Vector(NamedTuple):
    """An embedding with its norm, computed once instead of on every comparison."""

    values: list[float]
    norm: float


def _vector(values: list[float]) -> _Vector:
    return _Vector(values, math.sqrt(sum(x * x for x in values)))


def _cosine(a: _Vector, b: _Vector) -> float:
    # Same sums in the same order as before the norms were cached, so scores (and
    # the published subsets that depend on them) are bit-identical.
    if len(a.values) != len(b.values):
        raise ValueError("embedding dimensions differ")
    dot = sum(map(operator.mul, a.values, b.values))
    norm = a.norm * b.norm
    return dot / norm if norm else 0.0


class InMemoryTranslationMemoryRepository:
    """List-backed repository for tests and DB-less runs (exhaustive cosine search).

    Writes take a lock, so the API can write back reviews from worker threads.
    """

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
        self._lock = threading.Lock()
        self._entries: list[tuple[TranslationMemoryEntry, _Vector]] = []
        self.add(entries)

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def entries(self) -> list[TranslationMemoryEntry]:
        """Stored entries in insertion order (a replaced review keeps its position)."""
        with self._lock:
            return [entry for entry, _ in self._entries]

    def domains(self) -> list[str]:
        """Distinct domains of the stored entries, sorted."""
        with self._lock:
            return sorted({entry.domain for entry, _ in self._entries})

    def add(self, entries: Iterable[TranslationMemoryEntry]) -> int:
        """Store entries; return how many were new.

        An identical entry already present is skipped. Reviewed entries go through
        `save_reviewed`, so a newer review of the same source replaces the old one.
        """
        entries = list(entries)
        reviewed = [e for e in entries if e.origin == "reviewed"]
        written = self.save_reviewed(reviewed).count("written") if reviewed else 0
        with self._lock:
            known = {entry.model_dump_json() for entry, _ in self._entries}
            new = []
            for entry in entries:
                key = entry.model_dump_json()
                if entry.origin != "reviewed" and key not in known:
                    known.add(key)
                    new.append(entry)
            vectors = self._embedder.embed([e.source_text for e in new]) if new else []
            self._entries.extend(zip(new, map(_vector, vectors), strict=True))
        return written + len(new)

    def save_reviewed(self, entries: Sequence[TranslationMemoryEntry]) -> list[WriteStatus]:
        _require_reviewed(entries)
        if not entries:
            return []
        vectors = self._embedder.embed([e.source_text for e in entries])
        statuses: list[WriteStatus] = []
        with self._lock:
            positions = {
                review_key(entry, self._embedder.name): index
                for index, (entry, _) in enumerate(self._entries)
                if entry.origin == "reviewed"
            }
            for entry, vector in zip(entries, vectors, strict=True):
                key = review_key(entry, self._embedder.name)
                if key in positions:
                    self._entries[positions[key]] = (entry, _vector(vector))
                    statuses.append("updated")
                else:
                    positions[key] = len(self._entries)
                    self._entries.append((entry, _vector(vector)))
                    statuses.append("written")
        return statuses

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            hashes = [content_hash(entry, self._embedder.name) for entry, _ in self._entries]
        return _snapshot(hashes, len(hashes), self._embedder.name)

    def search(
        self,
        pair: LangPair,
        domain: str,
        text: str,
        limit: int,
        *,
        exclude: Sequence[str] = (),
    ) -> list[TranslationMemoryMatch]:
        exclusion = _exclusion(pair, exclude)
        with self._lock:
            stored = list(self._entries)
        scoped = [
            (e, v)
            for e, v in stored
            if _same_direction(e, pair, domain)
            and not (exclusion and exclusion.rejects(Candidate(e.source_text, e.target_text, 0)))
        ]
        if not scoped or limit <= 0:
            return []
        query = _vector(self._embedder.embed([text])[0])
        nearest = sorted(
            (
                Candidate(
                    e.source_text,
                    e.target_text,
                    _cosine(query, vector),
                    reviewed=e.origin == "reviewed",
                )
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


def _direction(entry: TranslationMemoryEntry) -> tuple[str, ...]:
    return (
        entry.source_lang,
        entry.target_lang,
        entry.source_locale,
        entry.target_locale,
        entry.domain,
    )


def _sha256(fields: Iterable[str]) -> str:
    return hashlib.sha256("\x1f".join(fields).encode()).hexdigest()


def content_hash(entry: TranslationMemoryEntry, embedder_name: str) -> str:
    """Identity of a stored row: direction, domain, both texts and the embedder.

    A reviewed row also hashes its origin, so approving a pair that was already
    imported adds a reviewed row (with provenance) instead of colliding with the
    imported one. Hashes of imported rows are unchanged.
    """
    fields = (*_direction(entry), entry.source_text, entry.target_text, embedder_name)
    return _sha256((*fields, "reviewed") if entry.origin == "reviewed" else fields)


def review_key(entry: TranslationMemoryEntry, embedder_name: str) -> str:
    """Upsert key of a reviewed row: direction, domain, source text and embedder."""
    return _sha256((*_direction(entry), entry.source_text, embedder_name))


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

    def _row(self, entry: TranslationMemoryEntry, vector: list[float]) -> dict[str, Any]:
        review = entry.review
        return entry.model_dump(exclude={"review"}) | {
            "embedding": vector,
            "embedder": self._embedder.name,
            "content_hash": content_hash(entry, self._embedder.name),
            "review_key": review_key(entry, self._embedder.name) if review else None,
            "reviewer": review.reviewer if review else None,
            "reviewed_at": review.reviewed_at if review else None,
            "review_action": review.action if review else None,
            "machine_output": review.machine_output if review else None,
            "review_request_id": review.request_id if review else None,
        }

    def add(self, entries: Iterable[TranslationMemoryEntry]) -> int:
        """Embed and insert entries in batches; return how many rows were new.

        Rows already stored (same content hash) are skipped, so re-importing a
        file is a no-op. The origin of an existing row is not changed. Reviewed
        entries go through `save_reviewed` (upsert by review key).
        """
        entries = list(entries)
        reviewed = [e for e in entries if e.origin == "reviewed"]
        written = self.save_reviewed(reviewed).count("written") if reviewed else 0
        imported = [e for e in entries if e.origin != "reviewed"]
        for batch in batched(imported, EMBED_BATCH_SIZE):
            vectors = self._embedder.embed([e.source_text for e in batch])
            rows = [self._row(entry, vector) for entry, vector in zip(batch, vectors, strict=True)]
            statement = (
                insert(translation_memory_segment)
                .values(rows)
                .on_conflict_do_nothing(index_elements=["content_hash"])
                .returning(translation_memory_segment.c.id)
            )
            with self._engine.begin() as conn:
                written += len(conn.execute(statement).all())
        return written

    def save_reviewed(self, entries: Sequence[TranslationMemoryEntry]) -> list[WriteStatus]:
        """Upsert in one transaction; ``xmax = 0`` on the returned row means it was inserted."""
        _require_reviewed(entries)
        if not entries:
            return []
        vectors = self._embedder.embed([e.source_text for e in entries])
        t = translation_memory_segment.c
        replaced = (
            "target_text",
            "embedding",
            "content_hash",
            "reviewer",
            "reviewed_at",
            "review_action",
            "machine_output",
            "review_request_id",
        )
        statuses: list[WriteStatus] = []
        with self._engine.begin() as conn:
            # One statement per entry: a batch may review the same segment twice.
            for entry, vector in zip(entries, vectors, strict=True):
                statement = insert(translation_memory_segment).values(self._row(entry, vector))
                statement = statement.on_conflict_do_update(
                    index_elements=["review_key"],
                    index_where=t.review_key.is_not(None),
                    set_={name: statement.excluded[name] for name in replaced},
                )
                inserted: bool = conn.execute(
                    statement.returning(literal_column("xmax = 0").label("inserted"))
                ).scalar_one()
                statuses.append("written" if inserted else "updated")
        return statuses

    def domains(self) -> list[str]:
        """Distinct domains with rows for this embedder, sorted."""
        t = translation_memory_segment.c
        query = (
            select(distinct(t.domain)).where(t.embedder == self._embedder.name).order_by(t.domain)
        )
        with self._engine.connect() as conn:
            return list(conn.execute(query).scalars())

    def snapshot(self) -> dict[str, object]:
        t = translation_memory_segment.c
        query = select(t.content_hash).where(t.embedder == self._embedder.name)
        with self._engine.connect() as conn:
            hashes = list(conn.execute(query).scalars())
        return _snapshot([h for h in hashes if h], len(hashes), self._embedder.name)

    def search(
        self,
        pair: LangPair,
        domain: str,
        text: str,
        limit: int,
        *,
        exclude: Sequence[str] = (),
    ) -> list[TranslationMemoryMatch]:
        if limit <= 0:
            return []
        [query_vector] = self._embedder.embed([text])
        t = translation_memory_segment.c
        distance = t.embedding.cosine_distance(query_vector)
        query = (
            select(t.source_text, t.target_text, t.origin, distance.label("distance"))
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
            # Over-fetch when excluding so leaked rows do not use up the candidate pool.
            .limit(max(self._candidates, limit) + 2 * len(exclude))
        )
        with self._engine.connect() as conn:
            rows = conn.execute(query).all()
        candidates = [
            Candidate(
                r.source_text, r.target_text, 1.0 - r.distance, reviewed=r.origin == "reviewed"
            )
            for r in rows
        ]
        return rerank(
            text,
            candidates,
            get_profile(pair.source_lang),
            limit=limit,
            min_score=self._min_score,
            exclusion=_exclusion(pair, exclude),
        )
