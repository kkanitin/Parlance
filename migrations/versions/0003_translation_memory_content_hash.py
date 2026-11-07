"""Unique content hash on translation memory rows, so re-imports add no duplicates.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable: rows written before this migration have no hash and are left alone.
    op.add_column("translation_memory_segment", sa.Column("content_hash", sa.String(64)))
    op.create_index(
        "ux_translation_memory_segment_content_hash",
        "translation_memory_segment",
        ["content_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ux_translation_memory_segment_content_hash", table_name="translation_memory_segment"
    )
    op.drop_column("translation_memory_segment", "content_hash")
