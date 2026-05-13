"""add durable campaign state columns

Revision ID: 0002_durable_campaign_state
Revises: 0001_initial_schema
Create Date: 2026-05-13 00:00:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0002_durable_campaign_state"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _has_column(table_name: str, column_name: str) -> bool:
    columns = inspect(op.get_bind()).get_columns(table_name)
    return column_name in {column["name"] for column in columns}


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if not _has_column(table_name, column.name):
        op.add_column(table_name, column)


def upgrade() -> None:
    _add_column_if_missing("campaign_runs", sa.Column("started_at", sa.DateTime(timezone=True)))
    _add_column_if_missing("campaign_runs", sa.Column("stopped_at", sa.DateTime(timezone=True)))
    _add_column_if_missing("campaign_runs", sa.Column("config_snapshot_hashes", sa.JSON()))
    _add_column_if_missing("campaign_runs", sa.Column("eval_snapshot_hashes", sa.JSON()))
    _add_column_if_missing("campaign_runs", sa.Column("run_state", sa.JSON()))

    _add_column_if_missing("findings", sa.Column("title", sa.Text()))
    _add_column_if_missing("findings", sa.Column("judge_verdict", sa.JSON()))
    _add_column_if_missing(
        "findings",
        sa.Column("regression_recommended", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    _add_column_if_missing(
        "report_versions",
        sa.Column("review_state", sa.String(length=80), nullable=False, server_default="draft"),
    )

    _add_column_if_missing("human_review_actions", sa.Column("campaign_id", sa.String(length=120)))
    _add_column_if_missing(
        "human_review_actions",
        sa.Column(
            "operator_id",
            sa.String(length=120),
            nullable=False,
            server_default="shared-operator",
        ),
    )
    _add_column_if_missing(
        "human_review_actions",
        sa.Column("finding_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _add_column_if_missing(
        "human_review_actions",
        sa.Column("report_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    _add_column_if_missing(
        "human_review_actions",
        sa.Column("regression_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    _add_column_if_missing("regression_evals", sa.Column("gitlab_branch", sa.String(length=240)))
    _add_column_if_missing("regression_evals", sa.Column("merge_request_payload", sa.JSON()))
    _add_column_if_missing("regression_evals", sa.Column("merge_request_url", sa.Text()))
    _add_column_if_missing("regression_evals", sa.Column("export_error", sa.Text()))

    _add_column_if_missing(
        "cost_usage_records",
        sa.Column(
            "dollar_cost_unavailable",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    _add_column_if_missing(
        "cost_usage_records",
        sa.Column("runtime_ms", sa.Integer(), nullable=False, server_default="0"),
    )
    _add_column_if_missing(
        "cost_usage_records",
        sa.Column("browser_lane_duration_ms", sa.Integer(), nullable=False, server_default="0"),
    )
    _add_column_if_missing(
        "cost_usage_records",
        sa.Column("replay_count", sa.Integer(), nullable=False, server_default="0"),
    )
    _add_column_if_missing(
        "cost_usage_records",
        sa.Column("judge_escalation_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    for table_name, column_names in (
        (
            "cost_usage_records",
            (
                "judge_escalation_count",
                "replay_count",
                "browser_lane_duration_ms",
                "runtime_ms",
                "dollar_cost_unavailable",
            ),
        ),
        (
            "regression_evals",
            ("export_error", "merge_request_url", "merge_request_payload", "gitlab_branch"),
        ),
        (
            "human_review_actions",
            (
                "regression_approved",
                "report_approved",
                "finding_approved",
                "operator_id",
                "campaign_id",
            ),
        ),
        ("report_versions", ("review_state",)),
        ("findings", ("regression_recommended", "judge_verdict", "title")),
        (
            "campaign_runs",
            (
                "run_state",
                "eval_snapshot_hashes",
                "config_snapshot_hashes",
                "stopped_at",
                "started_at",
            ),
        ),
    ):
        existing = {column["name"] for column in inspect(op.get_bind()).get_columns(table_name)}
        for column_name in column_names:
            if column_name in existing:
                op.drop_column(table_name, column_name)
