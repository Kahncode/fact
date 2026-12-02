"""
drop usage windows: the factory stores no usage; a runner pauses its pools instead (`pool_pauses`).

Breaking by the rules: it drops `usage_windows`, `usage_accounts` and `runner_heartbeats.paused_until`, which an older
generation's runner writes through routes and a heartbeat field this version no longer has (`API_COMPAT` moves too).

Revision ID: f5b7c9d1e3a6
Revises: e4a6b8c0d2f5
Create Date: 2026-12-02 07:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f5b7c9d1e3a6"  # pragma: allowlist secret
down_revision: str | None = "e4a6b8c0d2f5"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
breaking = True


def upgrade() -> None:
    op.drop_table("usage_accounts")
    op.drop_table("usage_windows")
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.drop_column("paused_until")


def downgrade() -> None:
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.add_column(sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "usage_windows",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account", sa.String(length=50), nullable=False),
        sa.Column("window", sa.String(length=50), nullable=False),
        sa.Column("utilization", sa.Float(), nullable=False),
        sa.Column("resets_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rejected", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usage_windows")),
        sa.UniqueConstraint("account", "window", name="uq_usage_windows_account_window"),
    )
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
