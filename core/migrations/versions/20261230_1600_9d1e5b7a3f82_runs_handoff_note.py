"""
runs.handoff_note: the note a run leaves for its task's next run, text on its row and no longer a file.

`docs/spec/runs.md`, Handoff note. Additive: a nullable column. Notes stored as files are not converted.

Revision ID: 9d1e5b7a3f82
Revises: d8a3f6c1e9b5
Create Date: 2026-12-30 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d1e5b7a3f82"
down_revision: str | None = "d8a3f6c1e9b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("handoff_note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "handoff_note")
