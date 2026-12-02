"""
pool pauses: one pause per runner pool (`pool_pauses`), until when the scheduler starts no new task in it.

Additive: a new table.

Revision ID: c2e4f6a8b0d3
Revises: b1d3e5f7a9c2
Create Date: 2026-12-02 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c2e4f6a8b0d3"  # pragma: allowlist secret
down_revision: str | None = "b1d3e5f7a9c2"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pool_pauses",
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("set_by", sa.String(length=300), nullable=False),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("pool"),
    )


def downgrade() -> None:
    op.drop_table("pool_pauses")
