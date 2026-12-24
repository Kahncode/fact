"""
tasks.switched_on_at: when a scheduled task was last switched on, so a resume skips the fires it ignored while off.

Additive: a nullable column.

Revision ID: 4b8d1f7a3e62
Revises: 9c4e6a2d8f35
Create Date: 2026-12-24 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4b8d1f7a3e62"
down_revision: str | None = "9c4e6a2d8f35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("switched_on_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "switched_on_at")
