"""
step providers: the provider a step's harness value names, and every model that answered its session.

Additive: two nullable columns on `steps`.

Revision ID: f3b9d1c7e520
Revises: 8e2f6a4c1d70
Create Date: 2026-12-28 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3b9d1c7e520"
down_revision: str | None = "8e2f6a4c1d70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("steps", sa.Column("provider", sa.String(length=100), nullable=True))
    op.add_column("steps", sa.Column("served_models", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("steps", "served_models")
    op.drop_column("steps", "provider")
