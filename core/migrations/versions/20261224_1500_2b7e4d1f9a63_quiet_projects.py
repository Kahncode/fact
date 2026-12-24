"""
quiet projects: when a person last caught one up, and the starts waiting for a runner to serve theirs.

`docs/spec/scheduling.md`, Pausing a project. Additive: two nullable columns.

Revision ID: 2b7e4d1f9a63
Revises: c5e7a9b1d3f4
Create Date: 2026-12-24 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2b7e4d1f9a63"
down_revision: str | None = "c5e7a9b1d3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("caught_up_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("waiting_start", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "waiting_start")
    op.drop_column("projects", "caught_up_at")
