"""
chat history: what lists the ended chats and finds one by its messages (`docs/spec/chat-history.md`).

On Postgres, a trigram index on the messages' text (`pg_trgm`), so a word inside one is found without reading them all;
SQLite has no such index and searches plainly. On both, a task's runs by its key in any case, and the session runs by
when they ended. Additive: new indexes.

Revision ID: b7d3f1a9c5e2
Revises: e1c5b8d2f7a4
Create Date: 2026-12-30 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d3f1a9c5e2"
down_revision: str | None = "e1c5b8d2f7a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SESSIONS = sa.text("trigger = 'plan'")


def upgrade() -> None:
    op.create_index("ix_runs_task_key_lower", "runs", [sa.text("lower(task_key)")], unique=False)
    op.create_index(
        "ix_runs_sessions_ended_at",
        "runs",
        ["ended_at", "id"],
        unique=False,
        sqlite_where=SESSIONS,
        postgresql_where=SESSIONS,
    )
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_index(
        "ix_task_messages_body_trgm",
        "task_messages",
        ["body"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"body": "gin_trgm_ops"},
    )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":  # the extension stays: something else may use it by then
        op.drop_index("ix_task_messages_body_trgm", table_name="task_messages")
    op.drop_index("ix_runs_sessions_ended_at", table_name="runs")
    op.drop_index("ix_runs_task_key_lower", table_name="runs")
