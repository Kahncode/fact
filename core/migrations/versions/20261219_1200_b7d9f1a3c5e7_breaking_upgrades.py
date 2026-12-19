"""
breaking upgrades: the breaking upgrades a hosted deploy prepares, which hold the factory until they end.

`docs/spec/upgrades.md`, On the hosted factory. Additive: a new table.

Revision ID: b7d9f1a3c5e7
Revises: 201bf757f773
Create Date: 2026-12-19 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d9f1a3c5e7"
down_revision: str | None = "201bf757f773"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "breaking_upgrades",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("factory_sha", sa.String(length=40), nullable=False),
        sa.Column("from_sha", sa.String(length=40), nullable=False),
        sa.Column("reasons", sa.Text(), nullable=False),
        sa.Column("prepared_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("breaking_upgrades")
