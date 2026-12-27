"""
notification reasons: why a task is held and why PRs need a review, recorded apart from the title and the body.

Additive: two nullable columns. A notification sent before this has neither.

Revision ID: b7d4e2f90a16
Revises: e5c1a7d94b38
Create Date: 2026-12-27 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d4e2f90a16"
down_revision: str | None = "e5c1a7d94b38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch:
        batch.add_column(sa.Column("held_reason", sa.Text(), nullable=True))
        batch.add_column(sa.Column("review_reasons", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("notifications", schema=None) as batch:
        batch.drop_column("review_reasons")
        batch.drop_column("held_reason")
