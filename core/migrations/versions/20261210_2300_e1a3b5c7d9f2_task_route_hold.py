"""
task route hold: the routing error a scheduled start held the task for, and the version that answered it.

Additive: two nullable columns on `tasks`.

Revision ID: e1a3b5c7d9f2
Revises: d0f2a4b6c8e1
Create Date: 2026-12-10 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1a3b5c7d9f2"
down_revision: str | None = "d0f2a4b6c8e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("route_held_for", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("route_held_build", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "route_held_build")
    op.drop_column("tasks", "route_held_for")
