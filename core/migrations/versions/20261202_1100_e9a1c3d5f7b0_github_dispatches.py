"""
GitHub runners: `github_dispatches` (a run's Actions run id) and `run_tokens` (session credentials limited to a run).

Additive: two new tables.

Revision ID: e9a1c3d5f7b0
Revises: d8f0b2c4e6a9
Create Date: 2026-12-02 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9a1c3d5f7b0"  # pragma: allowlist secret
down_revision: str | None = "d8f0b2c4e6a9"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "github_dispatches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("repository", sa.String(length=300), nullable=False),
        sa.Column("actions_run_id", sa.String(length=30), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("actions_run_id"),
    )
    op.create_index(op.f("ix_github_dispatches_run_id"), "github_dispatches", ["run_id"], unique=False)
    op.create_table(
        "run_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(op.f("ix_run_tokens_run_id"), "run_tokens", ["run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_run_tokens_run_id"), table_name="run_tokens")
    op.drop_table("run_tokens")
    op.drop_index(op.f("ix_github_dispatches_run_id"), table_name="github_dispatches")
    op.drop_table("github_dispatches")
