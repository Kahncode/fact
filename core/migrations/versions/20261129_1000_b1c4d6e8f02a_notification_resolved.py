"""
notification resolved: when what a notification asked for stopped applying (`notifications.resolved_at`).

Additive: a nullable column. Existing notifications stay unresolved.

Revision ID: b1c4d6e8f02a
Revises: e8b3c5d27f19
Create Date: 2026-11-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b1c4d6e8f02a"  # pragma: allowlist secret
down_revision: str | None = "e8b3c5d27f19"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch_op:
        batch_op.drop_column("resolved_at")
