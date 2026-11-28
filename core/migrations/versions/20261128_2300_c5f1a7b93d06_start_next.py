"""
start_next: each mirrored task's dependency depth, and the per-pool lease that serializes `start_next`.

Additive: a new table, and `tasks.depth` with a server default.

Revision ID: c5f1a7b93d06
Revises: b4e0f6a82c95
Create Date: 2026-11-28 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5f1a7b93d06"  # pragma: allowlist secret
down_revision: str | None = "b4e0f6a82c95"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("depth", sa.Integer(), server_default="0", nullable=False))
    op.create_table(
        "pool_locks",
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("holder", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("again", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("pool", name=op.f("pk_pool_locks")),
    )


def downgrade() -> None:
    op.drop_table("pool_locks")
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("depth")
