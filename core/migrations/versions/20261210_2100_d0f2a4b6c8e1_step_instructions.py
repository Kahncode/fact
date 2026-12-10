"""
step instructions: `steps.instructions`, every instruction a person gave that an agent step's session received.

Each with its author, time, source (instructions for the next run, or Add instruction), how it reached the session
and its text (`fact.core.conversation.StepInstruction`), for the step panel's Instructions tab. Additive: one nullable
JSON column, None for a step that received none.

Revision ID: d0f2a4b6c8e1
Revises: c9e1f3a5b7d0
Create Date: 2026-12-10 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d0f2a4b6c8e1"
down_revision: str | None = "c9e1f3a5b7d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("steps", schema=None) as batch:
        batch.add_column(sa.Column("instructions", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("steps", schema=None) as batch:
        batch.drop_column("instructions")
