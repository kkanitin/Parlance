"""Record which embedder produced each translation memory vector.

Vectors from different embedders are not comparable, so search filters on this
column. Rows written before this migration are labelled ``unknown`` and are
never returned.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "translation_memory_segment",
        sa.Column("embedder", sa.String(64), nullable=False, server_default="unknown"),
    )
    op.alter_column("translation_memory_segment", "embedder", server_default=None)


def downgrade() -> None:
    op.drop_column("translation_memory_segment", "embedder")
