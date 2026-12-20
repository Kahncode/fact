"""
tasks key lower: an index on `lower(key)`, how every lookup of a mirrored task by key compares it.

Without it each lookup (`fact.api.mirror.store.find`, `find_many`) reads the whole table. Additive: a new index.

Revision ID: c4d6e8f0a2b4
Revises: e3a5c7d9f1b2
Create Date: 2026-12-20 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d6e8f0a2b4"
down_revision: str | None = "e3a5c7d9f1b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_tasks_key_lower", "tasks", [sa.text("lower(key)")], unique=False)


def downgrade() -> None:
    op.drop_index("ix_tasks_key_lower", table_name="tasks")
