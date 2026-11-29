"""
pool requests: on Postgres, `start_next` calls that found their pool's advisory lock held, for the holder to serve.

Additive: a new table.

Revision ID: d4e6f8a0b2c3
Revises: c3d5e7f9a1b2
Create Date: 2026-11-29 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e6f8a0b2c3"  # pragma: allowlist secret
down_revision: str | None = "c3d5e7f9a1b2"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pool_requests",
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("pool", name=op.f("pk_pool_requests")),
    )


def downgrade() -> None:
    op.drop_table("pool_requests")
