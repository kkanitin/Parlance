"""Record the naturalize pass's time per segment with a tuning experiment's speed (PAR-220).

The `naturalize` feature adds a stage to the pipeline's timings: the rewrite call after
the draft. ``experiment_speed`` gets its milliseconds per segment, as for the other
stages; NULL for a run without the feature or recorded before it.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("experiment_speed", sa.Column("naturalize_ms_per_segment", sa.Float()))


def downgrade() -> None:
    op.drop_column("experiment_speed", "naturalize_ms_per_segment")
