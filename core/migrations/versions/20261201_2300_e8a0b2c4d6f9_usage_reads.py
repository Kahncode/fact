"""
usage reads: one shared read per harness account (`usage_accounts`), and whether a window is rejecting.

Additive: a new table, and a column with a server default.

Revision ID: e8a0b2c4d6f9
Revises: d7f9a1c3e5f8
Create Date: 2026-12-01 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8a0b2c4d6f9"  # pragma: allowlist secret
down_revision: str | None = "d7f9a1c3e5f8"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "usage_accounts",
        sa.Column("account", sa.String(length=50), nullable=False),
        sa.Column("read_claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_by", sa.String(length=200), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failures", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("account"),
    )
    with op.batch_alter_table("usage_windows", schema=None) as batch:
        batch.add_column(sa.Column("rejected", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("usage_windows", schema=None) as batch:
        batch.drop_column("rejected")
    op.drop_table("usage_accounts")
