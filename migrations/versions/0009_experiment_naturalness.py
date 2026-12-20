"""Record each tuning experiment's naturalness against another run or the reference (PAR-218).

Adds ``experiment_naturalness``: per experiment, direction and comparison, the pairwise
naturalness judge's numbers from `eval-naturalness` (win rate with its interval and
p-value, tie share, position bias, meaning-changed shares, judge cost) and how they were
judged (genre, layout, judge model and template, repeats, seed). No text.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "experiment_naturalness",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "experiment_id",
            sa.BigInteger(),
            sa.ForeignKey("experiment.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pair", sa.String(16), nullable=False),
        sa.Column("against_run_id", sa.String(64)),
        sa.Column("against_variant", sa.String(128)),
        sa.Column("genre", sa.String(64), nullable=False),
        sa.Column("layout", sa.String(16), nullable=False),
        sa.Column("judge_model", sa.String(128), nullable=False),
        sa.Column("judge_template", sa.String(64), nullable=False),
        sa.Column("repeats", sa.Integer(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("items", sa.Integer(), nullable=False),
        sa.Column("judged", sa.Integer(), nullable=False),
        sa.Column("win_rate", sa.Float()),
        sa.Column("ci_low", sa.Float()),
        sa.Column("ci_high", sa.Float()),
        sa.Column("p_value", sa.Float()),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("tie_share", sa.Float()),
        sa.Column("first_preferred_share", sa.Float()),
        sa.Column("meaning_changed_against", sa.Float()),
        sa.Column("meaning_changed_self", sa.Float()),
        sa.Column("unparsed", sa.Integer(), nullable=False),
        sa.Column("failed_repeats", sa.Integer(), nullable=False),
        sa.Column("judge_cost_usd", sa.Float()),
    )


def downgrade() -> None:
    op.drop_table("experiment_naturalness")
