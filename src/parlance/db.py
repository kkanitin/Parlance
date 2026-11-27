"""Database schema (SQLAlchemy Core) and engine factory.

Core tables rather than ORM classes: the repositories issue a handful of simple
queries and plain tables keep them readable. Alembic migrations are written by
hand to match this module; ``alembic check`` in CI fails if the two drift apart.
"""

from functools import lru_cache

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    Integer,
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

# Translation scoring (PAR-189, migration 0005). Scores, gate results and error metadata
# only: no customer text (no spans, explanations or segment text), so the columns are
# numbers, flags and short names. `tests/unit/test_scorecard_tables.py` pins them and fails
# on a Text column.
scorecard = Table(
    "scorecard",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("source_lang", String(8), nullable=False),  # profile codes
    Column("target_lang", String(8), nullable=False),
    Column("domain", String(64)),  # NULL = no domain
    Column("has_reference", Boolean, nullable=False),
    Column("segment_count", Integer, nullable=False),
    Column("source_words", Integer, nullable=False),
    # Scores 0-100; NULL = the layer did not run.
    Column("overall", Float),
    Column("capped", Boolean, nullable=False),
    Column("mqm", Float),
    Column("terminology", Float),
    Column("terminology_adherence", Float),
    Column("terminology_consistency", Float),
    Column("metric", Float),
    Column("metric_name", String(64)),
    Column("chrf", Float),
    Column("comet", Float),
    Column("comet_model", String(128)),
    # Gate results; NULL = the gate did not run.
    Column("gate_facts", Boolean),
    Column("gate_negation", Boolean),
    Column("gate_identifiers", Boolean),
    Column("gate_omission", Boolean),
    Column("gate_format", Boolean),
    Column("translationese_count", Integer),
    Column("dropped_annotations", Integer, nullable=False),
    Column("critic_model", String(128)),
    Column("critique_template", String(64)),
    # The fixed weights the overall score used.
    Column("weight_mqm", Float, nullable=False),
    Column("weight_terminology", Float, nullable=False),
    Column("weight_metric", Float, nullable=False),
    Column("critical_cap", Float, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost_usd", Float),
    Index("ix_scorecard_pair_created", "source_lang", "target_lang", "created_at"),
)

scorecard_error = Table(
    "scorecard_error",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "scorecard_id",
        BigInteger,
        ForeignKey("scorecard.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("segment_index", Integer),  # NULL = the document as a whole
    Column("layer", String(8), nullable=False),  # gate | mqm
    Column("category", String(32), nullable=False),  # gate name or MQM category
    Column("subtype", String(32)),  # e.g. translationese
    Column("severity", String(16), nullable=False),  # minor | major | critical
    Index("ix_scorecard_error_scorecard_id", "scorecard_id"),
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
