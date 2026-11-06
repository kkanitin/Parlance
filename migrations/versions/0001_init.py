"""Initial schema: pgvector, glossary_term, translation_memory_segment.

Revision ID: 0001
Revises:
Create Date: 2026-11-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIM = 1024  # BGE-M3; frozen here on purpose so later changes need a migration


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "glossary_term",
        sa.Column("term_id", sa.String(64), primary_key=True),
        sa.Column("source_lang", sa.String(8), nullable=False),
        sa.Column("target_lang", sa.String(8), nullable=False),
        sa.Column("source_locale", sa.String(16)),
        sa.Column("target_locale", sa.String(16)),
        sa.Column("domain", sa.String(64), nullable=False),
        sa.Column("source_term", sa.Text, nullable=False),
        sa.Column("target_term", sa.Text, nullable=False),
        sa.Column("forbidden_variants", ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "ix_glossary_term_pair_domain", "glossary_term", ["source_lang", "target_lang", "domain"]
    )

    op.create_table(
        "translation_memory_segment",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("source_lang", sa.String(8), nullable=False),
        sa.Column("target_lang", sa.String(8), nullable=False),
        sa.Column("source_locale", sa.String(16), nullable=False),
        sa.Column("target_locale", sa.String(16), nullable=False),
        sa.Column("domain", sa.String(64), nullable=False),
        sa.Column("source_text", sa.Text, nullable=False),
        sa.Column("target_text", sa.Text, nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM)),
        sa.Column("origin", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "ix_translation_memory_segment_pair_domain",
        "translation_memory_segment",
        ["source_locale", "target_locale", "domain"],
    )
    # Approximate nearest-neighbour index for cosine similarity on embeddings.
    op.execute(
        "CREATE INDEX ix_translation_memory_segment_embedding "
        "ON translation_memory_segment USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.drop_table("translation_memory_segment")
    op.drop_table("glossary_term")
