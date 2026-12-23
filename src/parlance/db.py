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
    UniqueConstraint,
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

# A variant's label names each of its features and its model, and grows with every feature
# (128 until migration 0011). Labels come from the code and the model name, never from a text.
MAX_LABEL_LENGTH = 256

# Quality tuning experiments (PAR-201, migration 0006): what an eval run's variant was
# configured with and its scorecard summary per direction. Configuration and scores only,
# never source or translated text (`tests/unit/test_experiment_tables.py`).
experiment = Table(
    "experiment",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("recorded_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("run_id", String(64), nullable=False),  # the run folder's name
    Column(
        "variant", String(MAX_LABEL_LENGTH), nullable=False
    ),  # a mode, `full@model` or `llm[...]`
    Column("started_at", DateTime(timezone=True)),
    Column("dataset_version", String(64)),
    Column("dataset_file", String(128), nullable=False),  # file name, e.g. test_set.tuning.jsonl
    Column("dataset_sha256", String(64), nullable=False),
    Column("subset", String(32)),  # s, m, tuning, held_out; NULL = the full set
    Column("items", Integer, nullable=False),
    Column("git_sha", String(64)),
    Column("engine", String(16), nullable=False),  # llm | machine
    Column("machine", String(16)),  # google | deepl
    Column("model", String(128)),
    Column("temperature", Float),
    Column("prompt_template", String(64)),  # e.g. translate.v1@8efe4b52; NULL for machine
    # enabled context features, "+"-joined
    Column("features", String(MAX_LABEL_LENGTH), nullable=False),
    Column("memory_limit", Integer),
    Column("memory_min_score", Float),
    Column("memory_embedder", String(64)),
    Column("memory_sha256", String(64)),
    Column("glossary_source", String(128)),
    Column("glossary_sha256", String(64)),
    Column("critic_model", String(128)),
    Column("critique_template", String(64)),
    Column("judge_repeats", Integer, nullable=False),
    Column("metric_name", String(128)),
    Column("weight_mqm", Float, nullable=False),
    Column("weight_terminology", Float, nullable=False),
    Column("weight_metric", Float, nullable=False),
    Column("critical_cap", Float, nullable=False),
    # `eval --target-locale` overrides, as "en=en-US" (comma-separated); NULL = none (0007).
    Column("target_locales", String(64)),
    # Speed conditions (PAR-229, 0008): calls in flight and the client machine, e.g.
    # "Windows-11-10.0.26300-SP0, 16 CPUs, 31.7 GB"; NULL in runs made before.
    Column("concurrency", Integer),
    Column("measured_on", String(128)),
    UniqueConstraint("run_id", "variant", name="uq_experiment_run_variant"),
)

experiment_score = Table(
    "experiment_score",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "experiment_id",
        BigInteger,
        ForeignKey("experiment.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("pair", String(16), nullable=False),  # en->th
    Column("items", Integer, nullable=False),
    Column("scored", Integer, nullable=False),
    Column("l1_failed_items", Integer, nullable=False),
    Column("gate_facts", Integer, nullable=False),  # failed items per gate
    Column("gate_negation", Integer, nullable=False),
    Column("gate_identifiers", Integer, nullable=False),
    Column("gate_omission", Integer, nullable=False),
    Column("gate_format", Integer, nullable=False),
    # Scores 0-100; NULL = the layer did not run on any item.
    Column("terminology_adherence", Float),
    Column("terminology_consistency", Float),
    Column("metric", Float),
    Column("mqm", Float),
    Column("mqm_major_per_500_words", Float),
    Column("mqm_minor_per_500_words", Float),
    Column("english_words", Integer, nullable=False),
    Column("overall", Float),
    Column("judge_cost_usd", Float),  # the scoring critic's cost (named cost_usd before 0008)
    UniqueConstraint("experiment_id", "pair", name="uq_experiment_score_pair"),
)

# An experiment's speed and translation cost per direction (PAR-229, migration 0008), from
# the run's speed.json (`eval/speed.py` defines every number). Numbers only; a column is
# NULL when the run did not record it (runs before PAR-229 have model time and cost only).
experiment_speed = Table(
    "experiment_speed",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "experiment_id",
        BigInteger,
        ForeignKey("experiment.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("pair", String(16), nullable=False),
    Column("translated", Integer, nullable=False),
    Column("segments", Integer, nullable=False),
    Column("timed", Integer, nullable=False),
    Column("item_ms_p50", Float),
    Column("item_ms_p95", Float),
    Column("segment_ms_p50", Float),
    Column("segment_ms_p95", Float),
    Column("model_ms_per_segment_p50", Float),
    Column("model_ms_per_segment_p95", Float),
    Column("documents", Integer, nullable=False),
    Column("document_ms_mean", Float),
    Column("document_ms_p95", Float),
    # Milliseconds per segment by stage.
    Column("document_context_ms_per_segment", Float),
    Column("retrieve_ms_per_segment", Float),
    Column("translate_ms_per_segment", Float),
    Column("critique_ms_per_segment", Float),
    Column("refine_ms_per_segment", Float),
    Column("naturalize_ms_per_segment", Float),  # PAR-220, migration 0010
    Column("quality_ms_per_segment", Float),
    Column("check_ms_per_segment", Float),
    Column("model_calls_per_segment", Float),
    Column("input_tokens_per_segment", Float),
    Column("output_tokens_per_segment", Float),
    Column("translation_cost_usd", Float),
    Column("cost_usd_per_1k_segments", Float),
    Column("pricing", String(64)),  # where the costs came from, comma-separated
    Column("rate_limit_retries", Integer, nullable=False),
    Column("retry_ms", Float, nullable=False),
    UniqueConstraint("experiment_id", "pair", name="uq_experiment_speed_pair"),
)


# An experiment's naturalness against another run or the reference, per direction (PAR-218,
# migration 0009), from `eval-naturalness`'s report in the run folder (`eval/naturalness.py`
# defines every number). Numbers and settings only; the judge's reasons are never kept.
experiment_naturalness = Table(
    "experiment_naturalness",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "experiment_id",
        BigInteger,
        ForeignKey("experiment.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("pair", String(16), nullable=False),
    # What the experiment (B) was judged against (A): a run and variant, or NULL for the
    # dataset reference.
    Column("against_run_id", String(64)),
    Column("against_variant", String(MAX_LABEL_LENGTH)),
    Column("genre", String(64), nullable=False),
    Column("layout", String(16), nullable=False),  # kept | flattened (line breaks removed)
    Column("judge_model", String(128), nullable=False),
    Column("judge_template", String(64), nullable=False),  # e.g. naturalness.v1@1a2b3c4d
    Column("repeats", Integer, nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("items", Integer, nullable=False),
    Column("judged", Integer, nullable=False),
    Column("win_rate", Float),  # 0-100: how often B read more native, ties half
    Column("ci_low", Float),
    Column("ci_high", Float),
    Column("p_value", Float),
    Column("verdict", String(16), nullable=False),  # a | b | none
    Column("tie_share", Float),
    Column("first_preferred_share", Float),  # position bias
    Column("meaning_changed_against", Float),  # % of items: A changed the meaning
    Column("meaning_changed_self", Float),  # % of items: B changed the meaning
    Column("unparsed", Integer, nullable=False),
    Column("failed_repeats", Integer, nullable=False),
    Column("judge_cost_usd", Float),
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
