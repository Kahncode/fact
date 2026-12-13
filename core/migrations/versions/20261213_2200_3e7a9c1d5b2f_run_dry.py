"""
run dry: `runs.dry`, a dry run touching nothing outside it (`fact.core.dry_run`).

The API refuses a dry run's GitHub tokens and task writes from it. Additive: one column with a server default.

Revision ID: 3e7a9c1d5b2f
Revises: f3b5d7e9a1c4
Create Date: 2026-12-13 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3e7a9c1d5b2f"
down_revision: str | None = "f3b5d7e9a1c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.add_column(sa.Column("dry", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_column("dry")
