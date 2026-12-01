"""
internal projects: `projects.internal` marks the factory's own project, which only a factory admin reaches.

Additive: one column with server default false; the API sets it for `factory` at every start.

Revision ID: b1d3e5f7a9c2
Revises: a0c2d4e6f8b1
Create Date: 2026-12-02 03:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b1d3e5f7a9c2"  # pragma: allowlist secret
down_revision: str | None = "a0c2d4e6f8b1"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.add_column(sa.Column("internal", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.drop_column("internal")
