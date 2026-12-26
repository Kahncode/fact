"""
task_messages.questions and answers: what the agent asked with its reply, and a person's answers to it.

`docs/spec/planning-sessions.md`, What the agent asks. Additive: two columns with a server default.

Revision ID: b4e8c1d73f52
Revises: 2e7b9d4c6a18
Create Date: 2026-12-25 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4e8c1d73f52"
down_revision: str | None = "2e7b9d4c6a18"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("task_messages", schema=None) as batch:
        batch.add_column(sa.Column("questions", sa.JSON(), server_default="[]", nullable=False))
        batch.add_column(sa.Column("answers", sa.JSON(), server_default="[]", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("task_messages", schema=None) as batch:
        batch.drop_column("answers")
        batch.drop_column("questions")
