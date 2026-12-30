"""
chat_uploads: the files a person attached to a chat's message that is not sent yet.

`docs/spec/chat-files.md`. Additive: one new table.

Revision ID: b7d2f4c8e6a1
Revises: e1c5b8d2f7a4
Create Date: 2026-12-30 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2f4c8e6a1"
down_revision: str | None = "e1c5b8d2f7a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chat_uploads",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("media_type", sa.String(length=200), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name=op.f("fk_chat_uploads_project_id_projects")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_chat_uploads_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_uploads")),
    )
    op.create_index(op.f("ix_chat_uploads_project_id"), "chat_uploads", ["project_id"])
    op.create_index(op.f("ix_chat_uploads_created_at"), "chat_uploads", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_chat_uploads_created_at"), table_name="chat_uploads")
    op.drop_index(op.f("ix_chat_uploads_project_id"), table_name="chat_uploads")
    op.drop_table("chat_uploads")
