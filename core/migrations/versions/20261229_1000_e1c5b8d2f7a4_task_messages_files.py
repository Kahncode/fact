"""
task_messages.files: the files a message shows, whose bytes are in the artifact store under its run.

`docs/spec/chat-files.md`. Additive: one column with a server default.

Revision ID: e1c5b8d2f7a4
Revises: c9e4a7b2d1f6
Create Date: 2026-12-29 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1c5b8d2f7a4"
down_revision: str | None = "c9e4a7b2d1f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("task_messages", sa.Column("files", sa.JSON(), server_default="[]", nullable=False))


def downgrade() -> None:
    op.drop_column("task_messages", "files")
