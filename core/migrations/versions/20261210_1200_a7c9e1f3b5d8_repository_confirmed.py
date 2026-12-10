"""
repository confirmed: `repositories.confirmed_by` and `confirmed_at`, who confirmed a repository a project names, and when.

A repository gets a run's tokens only once confirmed (`docs/spec/19-cloud.md`, A repository is confirmed once).
Additive: two nullable columns on `repositories`, `confirmed_by` with its foreign key to `users`.

Revision ID: a7c9e1f3b5d8
Revises: f6b8d0e2a4c7
Create Date: 2026-12-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c9e1f3b5d8"
down_revision: str | None = "f6b8d0e2a4c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("repositories", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "confirmed_by",
                sa.Integer(),
                sa.ForeignKey("users.id", name="fk_repositories_confirmed_by_users"),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("repositories", schema=None) as batch:
        batch.drop_column("confirmed_at")
        batch.drop_column("confirmed_by")
