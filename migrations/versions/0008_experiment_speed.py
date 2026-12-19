"""Record each tuning experiment's speed and translation cost (PAR-229).

Adds ``experiment_speed``: per experiment and direction, the run's speed.json numbers
(latency p50/p95 per item, segment and document, milliseconds per stage, model calls,
tokens and translation cost per segment). Adds the conditions they were measured under to
``experiment`` (``concurrency``, ``measured_on``), and renames ``experiment_score.cost_usd``
to ``judge_cost_usd``: it always was the scoring critic's cost, not the translation's.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STAGES = ("document_context", "retrieve", "translate", "critique", "refine", "quality", "check")


def upgrade() -> None:
    op.add_column("experiment", sa.Column("concurrency", sa.Integer()))
    op.add_column("experiment", sa.Column("measured_on", sa.String(128)))
    op.alter_column("experiment_score", "cost_usd", new_column_name="judge_cost_usd")
    op.create_table(
        "experiment_speed",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "experiment_id",
            sa.BigInteger(),
            sa.ForeignKey("experiment.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pair", sa.String(16), nullable=False),
        sa.Column("translated", sa.Integer(), nullable=False),
        sa.Column("segments", sa.Integer(), nullable=False),
        sa.Column("timed", sa.Integer(), nullable=False),
        sa.Column("item_ms_p50", sa.Float()),
        sa.Column("item_ms_p95", sa.Float()),
        sa.Column("segment_ms_p50", sa.Float()),
        sa.Column("segment_ms_p95", sa.Float()),
        sa.Column("model_ms_per_segment_p50", sa.Float()),
        sa.Column("model_ms_per_segment_p95", sa.Float()),
        sa.Column("documents", sa.Integer(), nullable=False),
        sa.Column("document_ms_mean", sa.Float()),
        sa.Column("document_ms_p95", sa.Float()),
        *(sa.Column(f"{stage}_ms_per_segment", sa.Float()) for stage in STAGES),
        sa.Column("model_calls_per_segment", sa.Float()),
        sa.Column("input_tokens_per_segment", sa.Float()),
        sa.Column("output_tokens_per_segment", sa.Float()),
        sa.Column("translation_cost_usd", sa.Float()),
        sa.Column("cost_usd_per_1k_segments", sa.Float()),
        sa.Column("pricing", sa.String(64)),
        sa.Column("rate_limit_retries", sa.Integer(), nullable=False),
        sa.Column("retry_ms", sa.Float(), nullable=False),
        sa.UniqueConstraint("experiment_id", "pair", name="uq_experiment_speed_pair"),
    )


def downgrade() -> None:
    op.drop_table("experiment_speed")
    op.alter_column("experiment_score", "judge_cost_usd", new_column_name="cost_usd")
    op.drop_column("experiment", "measured_on")
    op.drop_column("experiment", "concurrency")
