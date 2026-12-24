"""
projects.paused_at: when a person paused the project, so a resume knows which scheduled tasks missed a fire.

Additive: a nullable column.

Revision ID: 9c4e6a2d8f35
Revises: 7d3a9c5e1b28
Create Date: 2026-12-24 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c4e6a2d8f35"
down_revision: str | None = "7d3a9c5e1b28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("paused_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "paused_at")
