"""
step inputs: what a step attempt received (`steps.inputs`), beside its `outputs`, for the run page's Inputs tab.

Additive: a nullable column. Steps recorded before it read None; the UI falls back to their input artifacts.

Revision ID: b5d7f9a1c3e6
Revises: a4c6e8f0b2d5
Create Date: 2026-12-01 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5d7f9a1c3e6"  # pragma: allowlist secret
down_revision: str | None = "a4c6e8f0b2d5"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("steps", schema=None) as batch:
        batch.add_column(sa.Column("inputs", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("steps", schema=None) as batch:
        batch.drop_column("inputs")
