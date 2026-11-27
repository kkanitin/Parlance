"""Scorecard storage for translation scoring (PAR-189).

``scorecard`` holds one row per scored translation (scores, gate results, the fixed
weights used, model names, tokens and cost); ``scorecard_error`` one row per error
(segment index, layer, category, subtype, severity). Neither holds customer text: no
spans, explanations or segment text.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scorecard",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("source_lang", sa.String(8), nullable=False),
        sa.Column("target_lang", sa.String(8), nullable=False),
        sa.Column("domain", sa.String(64)),
        sa.Column("has_reference", sa.Boolean, nullable=False),
        sa.Column("segment_count", sa.Integer, nullable=False),
        sa.Column("source_words", sa.Integer, nullable=False),
        sa.Column("overall", sa.Float),
        sa.Column("capped", sa.Boolean, nullable=False),
        sa.Column("mqm", sa.Float),
        sa.Column("terminology", sa.Float),
        sa.Column("terminology_adherence", sa.Float),
        sa.Column("terminology_consistency", sa.Float),
        sa.Column("metric", sa.Float),
        sa.Column("metric_name", sa.String(64)),
        sa.Column("chrf", sa.Float),
        sa.Column("comet", sa.Float),
        sa.Column("comet_model", sa.String(128)),
        sa.Column("gate_facts", sa.Boolean),
        sa.Column("gate_negation", sa.Boolean),
        sa.Column("gate_identifiers", sa.Boolean),
        sa.Column("gate_omission", sa.Boolean),
        sa.Column("gate_format", sa.Boolean),
        sa.Column("translationese_count", sa.Integer),
        sa.Column("dropped_annotations", sa.Integer, nullable=False),
        sa.Column("critic_model", sa.String(128)),
        sa.Column("critique_template", sa.String(64)),
        sa.Column("weight_mqm", sa.Float, nullable=False),
        sa.Column("weight_terminology", sa.Float, nullable=False),
        sa.Column("weight_metric", sa.Float, nullable=False),
        sa.Column("critical_cap", sa.Float, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("cost_usd", sa.Float),
    )
    op.create_index(
        "ix_scorecard_pair_created", "scorecard", ["source_lang", "target_lang", "created_at"]
    )
    op.create_table(
        "scorecard_error",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "scorecard_id",
            sa.BigInteger,
            sa.ForeignKey("scorecard.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("segment_index", sa.Integer),
        sa.Column("layer", sa.String(8), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("subtype", sa.String(32)),
        sa.Column("severity", sa.String(16), nullable=False),
    )
    op.create_index("ix_scorecard_error_scorecard_id", "scorecard_error", ["scorecard_id"])


def downgrade() -> None:
    op.drop_index("ix_scorecard_error_scorecard_id", table_name="scorecard_error")
    op.drop_table("scorecard_error")
    op.drop_index("ix_scorecard_pair_created", table_name="scorecard")
    op.drop_table("scorecard")
