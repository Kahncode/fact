"""
public projects: `projects.visibility`, `private` (the default) or `public`, set by an admin through the API.

Additive: one column with server default `private`, so every existing project stays private.

Revision ID: c2e4f6a8b0d3
Revises: b1d3e5f7a9c2
Create Date: 2026-12-02 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c2e4f6a8b0d3"  # pragma: allowlist secret
down_revision: str | None = "b1d3e5f7a9c2"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.add_column(sa.Column("visibility", sa.String(length=20), nullable=False, server_default="private"))


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.drop_column("visibility")
