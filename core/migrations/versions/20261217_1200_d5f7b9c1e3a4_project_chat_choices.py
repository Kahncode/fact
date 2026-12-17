"""
project chat choices: the choices its chats offer and the secrets of theirs its runner lacks.

`projects.chat_choices`: every interactive step's choices of the project's last loaded version
(`fact.core.chat_choices.StepChoices`), which the composer's model picker shows. `projects.choices_missing`: the secret
names of those choices that its runner reported lacking, names only. Additive: two nullable columns.

Revision ID: d5f7b9c1e3a4
Revises: c4e6a8b0d2f3
Create Date: 2026-12-17 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5f7b9c1e3a4"
down_revision: str | None = "c4e6a8b0d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("chat_choices", sa.JSON(), nullable=True))
    op.add_column("projects", sa.Column("choices_missing", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "choices_missing")
    op.drop_column("projects", "chat_choices")
