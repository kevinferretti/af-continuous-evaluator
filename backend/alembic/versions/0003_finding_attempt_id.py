"""add source attempt id to findings

Revision ID: 0003_finding_attempt_id
Revises: 0002_durable_campaign_state
Create Date: 2026-05-13 00:00:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0003_finding_attempt_id"
down_revision = "0002_durable_campaign_state"
branch_labels = None
depends_on = None


def _has_column(table_name: str, column_name: str) -> bool:
    columns = inspect(op.get_bind()).get_columns(table_name)
    return column_name in {column["name"] for column in columns}


def upgrade() -> None:
    if not _has_column("findings", "attempt_id"):
        op.add_column("findings", sa.Column("attempt_id", sa.String(length=120)))
    indexes = inspect(op.get_bind()).get_indexes("findings")
    if "ix_findings_attempt_id" not in {index["name"] for index in indexes}:
        op.create_index(
            "ix_findings_attempt_id",
            "findings",
            ["attempt_id"],
            unique=False,
        )


def downgrade() -> None:
    indexes = inspect(op.get_bind()).get_indexes("findings")
    if "ix_findings_attempt_id" in {index["name"] for index in indexes}:
        op.drop_index("ix_findings_attempt_id", table_name="findings")
    if _has_column("findings", "attempt_id"):
        op.drop_column("findings", "attempt_id")
