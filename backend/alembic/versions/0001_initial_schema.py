"""initial architecture schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-05-12 00:00:00.000000
"""
from __future__ import annotations

from agentforge.db import tables  # noqa: F401
from agentforge.db.base import Base
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(op.get_bind())


def downgrade() -> None:
    Base.metadata.drop_all(op.get_bind())
