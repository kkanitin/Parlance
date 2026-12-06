"""Record the target locale overrides of a tuning experiment (PAR-201, PAR-208).

``eval --target-locale`` changes what the translator, the gates and the critic see, so an
experiment run with en-US targets does not compare with one run with en-GB. The overrides
are stored as "en=en-US" (comma-separated); NULL means none.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("experiment", sa.Column("target_locales", sa.String(64)))


def downgrade() -> None:
    op.drop_column("experiment", "target_locales")
