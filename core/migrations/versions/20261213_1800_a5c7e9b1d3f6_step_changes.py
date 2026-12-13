"""
step changes: the artifact of what a writing step changed in git (`changes.json`), for its Files edited tab.

Additive: a nullable column.

Revision ID: a5c7e9b1d3f6
Revises: f3b5d7e9a1c4
Create Date: 2026-12-13 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a5c7e9b1d3f6"
down_revision: str | None = "f3b5d7e9a1c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("steps", sa.Column("changes_ref", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("steps", "changes_ref")
