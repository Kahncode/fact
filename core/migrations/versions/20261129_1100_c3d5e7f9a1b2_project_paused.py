"""
project paused: a paused project's tasks are not started by the scheduler (`projects.paused`).

Additive: a column with a server default. Existing projects stay running.

Revision ID: c3d5e7f9a1b2
Revises: b1c2d3e4f5a6
Create Date: 2026-11-29 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d5e7f9a1b2"  # pragma: allowlist secret
down_revision: str | None = "b1c2d3e4f5a6"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("paused", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("paused")
