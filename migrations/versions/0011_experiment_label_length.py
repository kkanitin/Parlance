"""Let a tuning experiment's variant label and feature list hold every feature (PAR-236).

A variant's label names its features and its model, so it grows with each feature: with
`locale_formatting` a full set on a named model passes 128 characters, and Postgres refuses
the row. ``experiment.variant``, ``experiment.features`` and
``experiment_naturalness.against_variant`` go from 128 to 256 characters.

The downgrade fails if a recorded label is longer than 128 characters: cutting it could make
two variants of a run the same, so delete those experiments first.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (table, column, nullable)
_LABELS = (
    ("experiment", "variant", False),
    ("experiment", "features", False),
    ("experiment_naturalness", "against_variant", True),
)


def _resize(old: int, new: int) -> None:
    for table, column, nullable in _LABELS:
        op.alter_column(
            table,
            column,
            existing_type=sa.String(old),
            type_=sa.String(new),
            existing_nullable=nullable,
        )


def upgrade() -> None:
    _resize(128, 256)


def downgrade() -> None:
    _resize(256, 128)
