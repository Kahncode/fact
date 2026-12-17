"""
shared runner slots: whether a runner's slots are shared with other pools, and whether it said it stopped.

`runner_heartbeats.shared` and `runner_heartbeats.stopped` (`docs/spec/runner-pools.md`, A machine's slots are shared
fairly; `docs/spec/connecting-a-runner.md`, Commands). Additive: nullable, and a column with a server default.

Revision ID: c4e8a2d6f0b3
Revises: a80a3fc6b1cb
Create Date: 2026-12-17 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a2d6f0b3"
down_revision: str | None = "a80a3fc6b1cb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runner_heartbeats", sa.Column("shared", sa.Boolean(), nullable=True))
    op.add_column("runner_heartbeats", sa.Column("stopped", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("runner_heartbeats", "stopped")
    op.drop_column("runner_heartbeats", "shared")
