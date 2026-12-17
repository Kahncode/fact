"""
reported commands: the commands each repository's sessions last listed, per harness (`reported_commands`).

The composer's menu of a chat shows them before its agent runs (`docs/spec/ui-chats.md`, The composer). Additive: a
new table.

Revision ID: d5f7b9c1e3a4
Revises: c4e6a8b0d2f3
Create Date: 2026-12-17 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5f7b9c1e3a4"
down_revision: str | None = "c4e6a8b0d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reported_commands",
        sa.Column("full_name", sa.String(length=300), nullable=False),
        sa.Column("harness", sa.String(length=100), nullable=False),
        sa.Column("commands", sa.JSON(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("full_name", "harness"),
    )


def downgrade() -> None:
    op.drop_table("reported_commands")
