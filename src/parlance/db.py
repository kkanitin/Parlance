"""Database schema (SQLAlchemy Core) and engine factory.

Core tables rather than ORM classes: the repositories issue a handful of simple
queries and plain tables keep them readable. Alembic migrations are written by
hand to match this module; ``alembic check`` in CI fails if the two drift apart.
"""

from functools import lru_cache

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Engine,
    Index,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY

from parlance.config import get_settings

# BGE-M3 dense vectors are 1024-dimensional. Changing embedder = new migration.
EMBEDDING_DIM = 1024

metadata = MetaData()

glossary_term = Table(
    "glossary_term",
    metadata,
    Column("term_id", String(64), primary_key=True),
    Column("source_lang", String(8), nullable=False),
    Column("target_lang", String(8), nullable=False),
    Column("source_locale", String(16)),  # NULL = any locale of source_lang
    Column("target_locale", String(16)),
    Column("domain", String(64), nullable=False),
    Column("source_term", Text, nullable=False),
    Column("target_term", Text, nullable=False),
    Column("forbidden_variants", ARRAY(Text), nullable=False, server_default="{}"),
    Column("notes", Text, nullable=False, server_default=""),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    Index("ix_glossary_term_pair_domain", "source_lang", "target_lang", "domain"),
)

translation_memory_segment = Table(
    "translation_memory_segment",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("source_lang", String(8), nullable=False),
    Column("target_lang", String(8), nullable=False),
    Column("source_locale", String(16), nullable=False),
    Column("target_locale", String(16), nullable=False),
    Column("domain", String(64), nullable=False),
    Column("source_text", Text, nullable=False),
    Column("target_text", Text, nullable=False),
    Column("embedding", Vector(EMBEDDING_DIM)),
    Column("embedder", String(64), nullable=False),  # Embedder.name that produced `embedding`
    Column("origin", String(32), nullable=False),  # public | synthetic | reviewed
    # sha256 of direction, domain, texts and embedder: makes re-imports idempotent
    Column("content_hash", String(64)),
    Column("created_at", DateTime(timezone=True), server_default=func.now()),
    # Review provenance, set only on origin = reviewed (migration 0004). `review_key`
    # (sha256 of direction, domain, source text and embedder) makes a newer review of
    # the same source replace the older one instead of adding a row.
    Column("review_key", String(64)),
    Column("reviewer", Text),
    Column("reviewed_at", DateTime(timezone=True)),
    Column("review_action", String(16)),  # approved | corrected
    Column("machine_output", Text),
    Column("review_request_id", Text),
    Index(
        "ix_translation_memory_segment_pair_domain",
        "source_locale",
        "target_locale",
        "domain",
    ),
    # Approximate nearest-neighbour index for cosine similarity (migration 0001).
    # alembic check compares its name and column, not the method or opclass.
    Index(
        "ix_translation_memory_segment_embedding",
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    ),
    Index("ux_translation_memory_segment_content_hash", "content_hash", unique=True),
    Index(
        "ux_translation_memory_segment_review_key",
        "review_key",
        unique=True,
        postgresql_where=text("review_key IS NOT NULL"),
    ),
)


@lru_cache
def get_engine() -> Engine:
    """Process-wide engine built from settings.

    ``connect_timeout`` makes a down database fail in seconds (callers map the error to
    503) instead of blocking the request until the OS gives up.
    """
    settings = get_settings()
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )
