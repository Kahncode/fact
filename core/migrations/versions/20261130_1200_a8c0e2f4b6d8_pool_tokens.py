"""
pool tokens: the keys runners join their pool with, stored hashed (`pool_tokens`).

Additive: a new table.

Revision ID: a8c0e2f4b6d8
Revises: f7b9d1e3a5c7
Create Date: 2026-11-30 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8c0e2f4b6d8"  # pragma: allowlist secret
down_revision: str | None = "f7b9d1e3a5c7"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pool_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    with op.batch_alter_table("pool_tokens", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_pool_tokens_pool"), ["pool"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("pool_tokens", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_pool_tokens_pool"))
    op.drop_table("pool_tokens")
