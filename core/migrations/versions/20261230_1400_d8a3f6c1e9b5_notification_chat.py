"""
notification chat: the icon a workflow gives its own notification, and the chat it offers to start.

Additive: the nullable `notifications.icon` and `notifications.chat`.

Revision ID: d8a3f6c1e9b5
Revises: b7d2f4c8e6a1
Create Date: 2026-12-30 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8a3f6c1e9b5"
down_revision: str | None = "b7d2f4c8e6a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("icon", sa.String(length=30), nullable=True))
    op.add_column("notifications", sa.Column("chat", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "chat")
    op.drop_column("notifications", "icon")
