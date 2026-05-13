"""add eval, category, and lane dimensions to cost records

Revision ID: 0004_cost_usage_dimensions
Revises: 0003_finding_attempt_id
Create Date: 2026-05-13 00:00:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0004_cost_usage_dimensions"
down_revision = "0003_finding_attempt_id"
branch_labels = None
depends_on = None


def _has_column(table_name: str, column_name: str) -> bool:
    columns = inspect(op.get_bind()).get_columns(table_name)
    return column_name in {column["name"] for column in columns}


def _ensure_index(table_name: str, column_name: str) -> None:
    index_name = f"ix_{table_name}_{column_name}"
    indexes = inspect(op.get_bind()).get_indexes(table_name)
    if index_name not in {index["name"] for index in indexes}:
        op.create_index(index_name, table_name, [column_name], unique=False)


def upgrade() -> None:
    for column in (
        sa.Column("eval_id", sa.String(length=120)),
        sa.Column("category", sa.String(length=120)),
        sa.Column("lane", sa.String(length=40)),
    ):
        if not _has_column("cost_usage_records", column.name):
            op.add_column("cost_usage_records", column)
        _ensure_index("cost_usage_records", column.name)


def downgrade() -> None:
    indexes = inspect(op.get_bind()).get_indexes("cost_usage_records")
    existing_indexes = {index["name"] for index in indexes}
    for column_name in ("lane", "category", "eval_id"):
        index_name = f"ix_cost_usage_records_{column_name}"
        if index_name in existing_indexes:
            op.drop_index(index_name, table_name="cost_usage_records")
        if _has_column("cost_usage_records", column_name):
            op.drop_column("cost_usage_records", column_name)
