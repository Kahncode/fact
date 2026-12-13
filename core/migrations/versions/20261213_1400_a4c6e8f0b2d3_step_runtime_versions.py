"""
step runtime versions: the harness CLI's version and the model the provider served, on each agent step.

Additive: two nullable columns on `steps`.

Revision ID: a4c6e8f0b2d3
Revises: f3b5d7e9a1c4
Create Date: 2026-12-13 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4c6e8f0b2d3"
down_revision: str | None = "f3b5d7e9a1c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("steps", sa.Column("harness_version", sa.String(length=100), nullable=True))
    op.add_column("steps", sa.Column("served_model", sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column("steps", "served_model")
    op.drop_column("steps", "harness_version")
