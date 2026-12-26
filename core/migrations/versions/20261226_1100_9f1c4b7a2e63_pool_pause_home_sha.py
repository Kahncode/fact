"""
pool_pauses: the home commit holding a workflow code error's file, which the project's banner links it at.

Additive: a nullable column.

Revision ID: 9f1c4b7a2e63
Revises: f6c2a9e4d817
Create Date: 2026-12-26 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9f1c4b7a2e63"
down_revision: str | None = "f6c2a9e4d817"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pool_pauses", sa.Column("home_sha", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("pool_pauses", "home_sha")
