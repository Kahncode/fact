"""
task route call: the `route` call a scheduled start left running, whose answer the next one reads.

Additive: three nullable columns on `tasks`.

Revision ID: c6e8a0b2d4f7
Revises: b3d5f7a9c1e4
Create Date: 2026-12-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c6e8a0b2d4f7"
down_revision: str | None = "b3d5f7a9c1e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("route_call_id", sa.String(length=400), nullable=True))
    op.add_column("tasks", sa.Column("route_call_build", sa.String(length=200), nullable=True))
    op.add_column("tasks", sa.Column("route_called_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "route_called_at")
    op.drop_column("tasks", "route_call_build")
    op.drop_column("tasks", "route_call_id")
