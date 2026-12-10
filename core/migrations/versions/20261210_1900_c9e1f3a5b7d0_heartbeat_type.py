"""
heartbeat type: `runner_heartbeats.type`, how a runner runs the pool it advertises (`docker` or `local`).

A runner decides how it runs a pool (`docs/spec/19-cloud.md`), and its heartbeat says it. Additive: one nullable
column, None for a runner that does not say.

Revision ID: c9e1f3a5b7d0
Revises: b8d0f2a4c6e9
Create Date: 2026-12-10 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e1f3a5b7d0"
down_revision: str | None = "b8d0f2a4c6e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.add_column(sa.Column("type", sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.drop_column("type")
