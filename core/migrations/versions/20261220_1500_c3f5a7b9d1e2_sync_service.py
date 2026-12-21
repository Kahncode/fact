"""
sync service: the task sync's leases (`sync_leases`) and each project's first sync request (`projects.first_sync_*`).

`docs/spec/task-mirror.md`, The sync job and The first sync. Additive: a new table, nullable columns and a column with
a server default.

Revision ID: c3f5a7b9d1e2
Revises: c4d6e8f0a2b4
Create Date: 2026-12-20 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3f5a7b9d1e2"
down_revision: str | None = "c4d6e8f0a2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sync_leases",
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("holder", sa.String(length=100), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("subject", sa.String(length=300), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_in_id", sa.String(length=100), nullable=True),
        sa.PrimaryKeyConstraint("name"),
    )
    op.add_column("projects", sa.Column("first_sync_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("first_sync_failures", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("projects", sa.Column("first_sync_retry_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "first_sync_retry_at")
    op.drop_column("projects", "first_sync_failures")
    op.drop_column("projects", "first_sync_requested_at")
    op.drop_table("sync_leases")
