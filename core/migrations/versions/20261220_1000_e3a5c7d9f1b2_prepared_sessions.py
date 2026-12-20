"""
prepared sessions: a person's chat session prepared while they type, until its first message takes it.

`docs/spec/planning-sessions.md`, Starting (`fact.core.prepared_sessions`). Additive: a new table.

Revision ID: e3a5c7d9f1b2
Revises: b7d9f1a3c5e7
Create Date: 2026-12-20 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e3a5c7d9f1b2"
down_revision: str | None = "b7d9f1a3c5e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "prepared_sessions",
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("project", sa.String(length=200), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("workflow", sa.String(length=20), nullable=False),
        sa.Column("task_key", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("run_id"),
        sa.UniqueConstraint("project", "user_id"),
    )


def downgrade() -> None:
    op.drop_table("prepared_sessions")
