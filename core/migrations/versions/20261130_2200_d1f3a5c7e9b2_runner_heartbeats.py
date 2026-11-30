"""
runner heartbeats: what each runner last advertised on each pool it serves (`runner_heartbeats`).

Additive: a new table.

Revision ID: d1f3a5c7e9b2
Revises: c0e2f4a6b8d1
Create Date: 2026-11-30 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1f3a5c7e9b2"  # pragma: allowlist secret
down_revision: str | None = "c0e2f4a6b8d1"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "runner_heartbeats",
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("machine_id", sa.String(length=200), nullable=False),
        sa.Column("slots", sa.Integer(), nullable=False),
        sa.Column("free", sa.Integer(), nullable=False),
        sa.Column("taken", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("pool", "machine_id"),
    )


def downgrade() -> None:
    op.drop_table("runner_heartbeats")
