"""
task gated by: what blocks a task, stored beside `waiting_on`, so a query decides every task state.

Additive: three nullable columns on `tasks`, computed by the task sync's next pass.

Revision ID: d7f9b1c3e5a8
Revises: f7b9d1e3a5c8
Create Date: 2026-12-24 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7f9b1c3e5a8"
down_revision: str | None = "f7b9d1e3a5c8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("gated_by", sa.String(length=300), nullable=True))
    op.add_column("tasks", sa.Column("waits_on_open", sa.Boolean(), nullable=True))
    op.add_column("tasks", sa.Column("waits_on_sub_issues", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "waits_on_sub_issues")
    op.drop_column("tasks", "waits_on_open")
    op.drop_column("tasks", "gated_by")
