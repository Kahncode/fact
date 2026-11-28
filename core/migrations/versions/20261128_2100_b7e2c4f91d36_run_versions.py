"""
run versions: the fact version and the config version (the git tree hash of `.fact/`) a run ran with.

Revision ID: b7e2c4f91d36
Revises: a3d9e5c71b84
Create Date: 2026-11-28 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7e2c4f91d36"  # pragma: allowlist secret
down_revision: str | None = "a3d9e5c71b84"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("fact_version", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("config_version", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("config_version")
        batch.drop_column("fact_version")
