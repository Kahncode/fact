"""
chat requests: `chat_requests`, what a chat's agent asked and did in fact, and `chat_grants`, what its person allowed.

`docs/spec/chat-access.md`. Additive: two new tables.

Revision ID: b7f1d3a9c5e2
Revises: a4d9c2e6f1b8
Create Date: 2026-12-31 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7f1d3a9c5e2"
down_revision: str | None = "a4d9c2e6f1b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REQUEST_INDEXES = ("project_id", "chat_run_id", "run_id", "user_id", "about_id", "call_hash")
GRANT_INDEXES = ("project_id", "chat_run_id", "user_id", "granted_project_id")


def upgrade() -> None:
    op.create_table(
        "chat_requests",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("chat_run_id", sa.String(length=32), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("about_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.String(length=20), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("allowed_by", sa.String(length=20), nullable=True),
        sa.Column("route", sa.String(length=300), nullable=False),
        sa.Column("call_hash", sa.String(length=64), nullable=False),
        sa.Column("call", sa.JSON(), nullable=False),
        sa.Column("words", sa.JSON(), nullable=False),
        sa.Column("starts_run", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("told_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["chat_run_id"], ["runs.id"]),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["about_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "chat_grants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("chat_run_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("route", sa.String(length=300), nullable=True),
        sa.Column("granted_project_id", sa.Integer(), nullable=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["chat_run_id"], ["runs.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["granted_project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for table, columns in (("chat_requests", REQUEST_INDEXES), ("chat_grants", GRANT_INDEXES)):
        for column in columns:
            op.create_index(op.f(f"ix_{table}_{column}"), table, [column], unique=False)


def downgrade() -> None:
    op.drop_table("chat_grants")
    op.drop_table("chat_requests")
