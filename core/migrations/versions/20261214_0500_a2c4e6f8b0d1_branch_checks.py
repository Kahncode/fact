"""
branch checks: each repository's default branch head and its failed checks, as fact last read them (`branch_checks`).

Read by the Project problems' `default_branch_red` (`fact.api.branch_checks`). Additive: a new table.

Revision ID: a2c4e6f8b0d1
Revises: f1a3c5e7b9d2
Create Date: 2026-12-14 05:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a2c4e6f8b0d1"
down_revision: str | None = "f1a3c5e7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "branch_checks",
        sa.Column("full_name", sa.String(length=300), nullable=False),
        sa.Column("branch", sa.String(length=200), nullable=False),
        sa.Column("sha", sa.String(length=64), nullable=False),
        sa.Column("red", sa.Boolean(), nullable=False),
        sa.Column("failed", sa.JSON(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("full_name"),
    )


def downgrade() -> None:
    op.drop_table("branch_checks")
