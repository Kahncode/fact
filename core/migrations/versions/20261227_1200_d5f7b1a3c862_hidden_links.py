"""
The mirror keeps that an issue has a blocker or a sub-issue the tracker does not show fact.

Revision ID: d5f7b1a3c862
Revises: c3a8e51f7d29
Create Date: 2026-12-27 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5f7b1a3c862"
down_revision: str | None = "c3a8e51f7d29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("hidden_blocker", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("tasks", sa.Column("hidden_sub_issue", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("tasks", sa.Column("waits_on_hidden", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("tasks", "waits_on_hidden")
    op.drop_column("tasks", "hidden_sub_issue")
    op.drop_column("tasks", "hidden_blocker")
