"""Review provenance on translation memory rows (reviewed translations write-back).

Rows with origin ``reviewed`` record who approved or corrected them, when, the
machine output they saw and the request it came from. ``review_key`` identifies
the reviewed segment (direction, domain, source text, embedder) so a newer review
replaces the older one. Existing rows keep NULL in every new column.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "translation_memory_segment"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("review_key", sa.String(64)))
    op.add_column(TABLE, sa.Column("reviewer", sa.Text))
    op.add_column(TABLE, sa.Column("reviewed_at", sa.DateTime(timezone=True)))
    op.add_column(TABLE, sa.Column("review_action", sa.String(16)))
    op.add_column(TABLE, sa.Column("machine_output", sa.Text))
    op.add_column(TABLE, sa.Column("review_request_id", sa.Text))
    op.create_index(
        "ux_translation_memory_segment_review_key",
        TABLE,
        ["review_key"],
        unique=True,
        postgresql_where=sa.text("review_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ux_translation_memory_segment_review_key", table_name=TABLE)
    for column in (
        "review_request_id",
        "machine_output",
        "review_action",
        "reviewed_at",
        "reviewer",
        "review_key",
    ):
        op.drop_column(TABLE, column)
