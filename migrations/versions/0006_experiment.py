"""Quality tuning experiments (PAR-201).

``experiment`` holds one row per (eval run, variant): the configuration a tuning
experiment changed (dataset, prompt template, model, features, translation memory and
glossary versions, judge settings, scoring weights). ``experiment_score`` holds its
scorecard summary per direction. Neither holds source or translated text.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "experiment",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("variant", sa.String(128), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("dataset_version", sa.String(64)),
        sa.Column("dataset_file", sa.String(128), nullable=False),
        sa.Column("dataset_sha256", sa.String(64), nullable=False),
        sa.Column("subset", sa.String(32)),
        sa.Column("items", sa.Integer, nullable=False),
        sa.Column("git_sha", sa.String(64)),
        sa.Column("engine", sa.String(16), nullable=False),
        sa.Column("machine", sa.String(16)),
        sa.Column("model", sa.String(128)),
        sa.Column("temperature", sa.Float),
        sa.Column("prompt_template", sa.String(64)),
        sa.Column("features", sa.String(128), nullable=False),
        sa.Column("memory_limit", sa.Integer),
        sa.Column("memory_min_score", sa.Float),
        sa.Column("memory_embedder", sa.String(64)),
        sa.Column("memory_sha256", sa.String(64)),
        sa.Column("glossary_source", sa.String(128)),
        sa.Column("glossary_sha256", sa.String(64)),
        sa.Column("critic_model", sa.String(128)),
        sa.Column("critique_template", sa.String(64)),
        sa.Column("judge_repeats", sa.Integer, nullable=False),
        sa.Column("metric_name", sa.String(128)),
        sa.Column("weight_mqm", sa.Float, nullable=False),
        sa.Column("weight_terminology", sa.Float, nullable=False),
        sa.Column("weight_metric", sa.Float, nullable=False),
        sa.Column("critical_cap", sa.Float, nullable=False),
        sa.UniqueConstraint("run_id", "variant", name="uq_experiment_run_variant"),
    )
    op.create_table(
        "experiment_score",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column(
            "experiment_id",
            sa.BigInteger,
            sa.ForeignKey("experiment.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pair", sa.String(16), nullable=False),
        sa.Column("items", sa.Integer, nullable=False),
        sa.Column("scored", sa.Integer, nullable=False),
        sa.Column("l1_failed_items", sa.Integer, nullable=False),
        sa.Column("gate_facts", sa.Integer, nullable=False),
        sa.Column("gate_negation", sa.Integer, nullable=False),
        sa.Column("gate_identifiers", sa.Integer, nullable=False),
        sa.Column("gate_omission", sa.Integer, nullable=False),
        sa.Column("gate_format", sa.Integer, nullable=False),
        sa.Column("terminology_adherence", sa.Float),
        sa.Column("terminology_consistency", sa.Float),
        sa.Column("metric", sa.Float),
        sa.Column("mqm", sa.Float),
        sa.Column("mqm_major_per_500_words", sa.Float),
        sa.Column("mqm_minor_per_500_words", sa.Float),
        sa.Column("english_words", sa.Integer, nullable=False),
        sa.Column("overall", sa.Float),
        sa.Column("cost_usd", sa.Float),
        sa.UniqueConstraint("experiment_id", "pair", name="uq_experiment_score_pair"),
    )


def downgrade() -> None:
    op.drop_table("experiment_score")
    op.drop_table("experiment")
