"""
task closed at: when the tracker closed a mirrored task (`tasks.closed_at`), for Home's Finished list.

Additive: a nullable column. Rows mirrored before it read None until the next sync pass reads them again.

Revision ID: a4c6e8f0b2d5
Revises: f3b5d7f9a1c4
Create Date: 2026-12-01 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4c6e8f0b2d5"  # pragma: allowlist secret
down_revision: str | None = "f3b5d7f9a1c4"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.add_column(sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.drop_column("closed_at")
