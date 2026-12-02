"""
project access: `users` (each person who signed in) and `project_access` (their role on each project, from GitHub).

Additive: two new tables.

Revision ID: d3f5a7b9c1e5
Revises: c2e4f6a8b0d3
Create Date: 2026-12-02 05:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3f5a7b9c1e5"  # pragma: allowlist secret
down_revision: str | None = "c2e4f6a8b0d3"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("supabase_id", sa.String(length=100), nullable=False),
        sa.Column("github_id", sa.Integer(), nullable=True),
        sa.Column("github_login", sa.String(length=100), nullable=True),
        sa.Column("factory_admin", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("supabase_id"),
    )
    op.create_index(op.f("ix_users_github_id"), "users", ["github_id"], unique=False)
    op.create_table(
        "project_access",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "project_id", name="uq_project_access_user_project"),
    )
    op.create_index(op.f("ix_project_access_project_id"), "project_access", ["project_id"], unique=False)
    op.create_index(op.f("ix_project_access_checked_at"), "project_access", ["checked_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_project_access_checked_at"), table_name="project_access")
    op.drop_index(op.f("ix_project_access_project_id"), table_name="project_access")
    op.drop_table("project_access")
    op.drop_index(op.f("ix_users_github_id"), table_name="users")
    op.drop_table("users")
