"""
A runner's heartbeat says why it does not run a pool's project.

Revision ID: c3a8e51f7d29
Revises: b7d4e2f90a16
Create Date: 2026-12-27 11:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3a8e51f7d29"
down_revision: str | None = "b7d4e2f90a16"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runner_heartbeats", sa.Column("serving_state", sa.String(20), nullable=True))


def downgrade() -> None:
    op.drop_column("runner_heartbeats", "serving_state")
