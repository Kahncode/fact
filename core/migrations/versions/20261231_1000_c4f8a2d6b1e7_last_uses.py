"""
last_uses, push_devices.browser: the browser a person last used fact in, notified before their others.

open_views.browser, open_views.used_at: the browser a tab is of, and when it was used, for the cards of ready chats.
`docs/spec/notifications.md`, On a device. Additive: a new table and nullable columns.

Revision ID: c4f8a2d6b1e7
Revises: 9d1e5b7a3f82
Create Date: 2026-12-31 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4f8a2d6b1e7"
down_revision: str | None = "9d1e5b7a3f82"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("push_devices", sa.Column("browser", sa.String(length=64), nullable=True))
    op.add_column("open_views", sa.Column("browser", sa.String(length=64), nullable=True))
    op.add_column("open_views", sa.Column("used_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "last_uses",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("browser", sa.String(length=64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_last_uses_user_id_users")),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_last_uses")),
    )


def downgrade() -> None:
    op.drop_table("last_uses")
    op.drop_column("open_views", "used_at")
    op.drop_column("open_views", "browser")
    op.drop_column("push_devices", "browser")
