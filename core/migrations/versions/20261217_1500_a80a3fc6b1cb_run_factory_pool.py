"""
run factory pool: whether a run that works for another project runs on the factory's pool (`runs.factory_pool`).

An AI edit of a project whose `.fact/project.yaml` does not read has no pool of the project's to run on
(`docs/spec/ui-chats.md`, AI edit). Additive: a column with a server default.

Revision ID: a80a3fc6b1cb
Revises: e6a8c0d2f4b6
Create Date: 2026-12-17 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a80a3fc6b1cb"
down_revision: str | None = "e6a8c0d2f4b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("factory_pool", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("runs", "factory_pool")
