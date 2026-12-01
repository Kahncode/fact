"""
task subject: the project an internal task fact created works on, when not its own (`tasks.subject`).

Additive: one nullable column, so a previous generation's rows read None.

Revision ID: f9b1c3d5e7a0
Revises: e8a0b2c4d6f9
Create Date: 2026-12-02 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f9b1c3d5e7a0"  # pragma: allowlist secret
down_revision: str | None = "e8a0b2c4d6f9"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.add_column(sa.Column("subject", sa.String(length=200), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tasks", schema=None) as batch:
        batch.drop_column("subject")
