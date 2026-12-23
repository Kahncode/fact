"""
pool pause's code error: the file and line of the workflow code error fact paused a pool for (`pool_pauses`).

`docs/spec/project-problems.md`, Workflow code errors: the project problem names them, and Fix with AI opens with them.
Additive: nullable columns.

Revision ID: d4b8e2f6a0c3
Revises: c7f2a9e4b1d8
Create Date: 2026-12-23 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4b8e2f6a0c3"
down_revision: str | None = "c7f2a9e4b1d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pool_pauses", sa.Column("file", sa.String(length=500), nullable=True))
    op.add_column("pool_pauses", sa.Column("line", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("pool_pauses", "line")
    op.drop_column("pool_pauses", "file")
