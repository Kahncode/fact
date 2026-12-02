"""
pool pauses: one pause per runner pool (`pool_pauses`), until when the scheduler starts no new task in it.

Additive: a new table.

Revision ID: e4a6b8c0d2f5
Revises: d3f5a7b9c1e5
Create Date: 2026-12-02 06:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4a6b8c0d2f5"  # pragma: allowlist secret
down_revision: str | None = "d3f5a7b9c1e5"  # pragma: allowlist secret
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
