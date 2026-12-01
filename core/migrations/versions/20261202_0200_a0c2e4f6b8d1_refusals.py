"""
refusals: a refused version's typed `refusal` on its notification, and why a runner holds its slots.

Additive: two nullable columns.

Revision ID: a0c2e4f6b8d1
Revises: f9b1c3d5e7a0
Create Date: 2026-12-02 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a0c2e4f6b8d1"  # pragma: allowlist secret
down_revision: str | None = "f9b1c3d5e7a0"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch:
        batch.add_column(sa.Column("refusal", sa.JSON(), nullable=True))
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.add_column(sa.Column("hold", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.drop_column("hold")
    with op.batch_alter_table("notifications", schema=None) as batch:
        batch.drop_column("refusal")
