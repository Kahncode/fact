"""
run end: which stage ended a `needs_human` run and how (`RunEnd`), for the held card.

Additive: one nullable JSON column on `runs`.

Revision ID: c3e5a7b9d1f4
Revises: b2d4f6a8c0e3
Create Date: 2026-12-03 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3e5a7b9d1f4"  # pragma: allowlist secret
down_revision: str | None = "b2d4f6a8c0e3"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("end", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "end")
