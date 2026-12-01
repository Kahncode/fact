"""
project status: `onboarding` from New project until its onboarding run activates it, else `active` (`projects.status`).

Additive: one column with server default `active`, so every project a previous generation registered is active.

Revision ID: a0c2d4e6f8b1
Revises: f9b1c3d5e7a0
Create Date: 2026-12-02 02:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a0c2d4e6f8b1"  # pragma: allowlist secret
down_revision: str | None = "f9b1c3d5e7a0"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.add_column(sa.Column("status", sa.String(length=20), nullable=False, server_default="active"))


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.drop_column("status")
