"""
projects.left_out_at: when a quiet project's runners were told to stop serving it, until one serves it again.

Additive: a nullable column.

Revision ID: 7d3a9c5e1b28
Revises: 2b7e4d1f9a63
Create Date: 2026-12-24 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7d3a9c5e1b28"
down_revision: str | None = "2b7e4d1f9a63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("left_out_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "left_out_at")
