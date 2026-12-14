"""
factory halt: the `factory_halt` table (`fact.core.scheduler_models.FactoryHalt`), the kill switch's halt.

Additive: a new table.

Revision ID: e7f9a1b3c5d7
Revises: d4b8e2f6a1c3
Create Date: 2026-12-14 03:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7f9a1b3c5d7"
down_revision: str | None = "d4b8e2f6a1c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "factory_halt",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("halted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("set_by", sa.String(length=300), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_factory_halt")),
    )


def downgrade() -> None:
    op.drop_table("factory_halt")
