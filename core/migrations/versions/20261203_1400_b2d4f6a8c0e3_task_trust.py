"""
task trust: whether a mirrored issue's text may reach an agent, who made it untrusted and how, and its hold.

Additive: four nullable columns on `tasks`.

Revision ID: b2d4f6a8c0e3
Revises: a1c3e5f7b9d2
Create Date: 2026-12-03 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2d4f6a8c0e3"  # pragma: allowlist secret
down_revision: str | None = "a1c3e5f7b9d2"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("trust", sa.String(length=20), nullable=True))
    op.add_column("tasks", sa.Column("untrusted_by", sa.String(length=100), nullable=True))
    op.add_column("tasks", sa.Column("untrusted_how", sa.String(length=20), nullable=True))
    op.add_column("tasks", sa.Column("trust_held_for", sa.String(length=130), nullable=True))


def downgrade() -> None:
    op.drop_column("tasks", "trust_held_for")
    op.drop_column("tasks", "untrusted_how")
    op.drop_column("tasks", "untrusted_by")
    op.drop_column("tasks", "trust")
