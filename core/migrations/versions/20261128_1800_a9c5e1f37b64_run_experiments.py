"""
run experiments: the variant of each experiment a run got at its start, with its payload; `{}` when only defaults.

Revision ID: a9c5e1f37b64
Revises: f8b4d0e26a53
Create Date: 2026-11-28 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a9c5e1f37b64"  # pragma: allowlist secret
down_revision: str | None = "f8b4d0e26a53"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("experiments", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("experiments")
