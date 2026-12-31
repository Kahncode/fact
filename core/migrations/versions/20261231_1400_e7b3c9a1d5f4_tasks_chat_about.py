"""
tasks.chat_about: what a chat opened over a page is about, on its session task.

`docs/spec/ui-chats.md`, A chat over any page. Additive: a nullable column.

Revision ID: e7b3c9a1d5f4
Revises: c4f8a2d6b1e7
Create Date: 2026-12-31 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7b3c9a1d5f4"
down_revision: str | None = "c4f8a2d6b1e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("chat_about", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "chat_about")
