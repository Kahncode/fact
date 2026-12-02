"""
task crawl: `task_cursors.crawl_page` and `crawl_done_at`, the slow full listing of a task repository.

Additive: two nullable columns.

Revision ID: d8f0b2c4e6a9
Revises: b7d9f1a3c5e8
Create Date: 2026-12-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8f0b2c4e6a9"  # pragma: allowlist secret
down_revision: str | None = "b7d9f1a3c5e8"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("task_cursors", schema=None) as batch:
        batch.add_column(sa.Column("crawl_page", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("crawl_done_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("task_cursors", schema=None) as batch:
        batch.drop_column("crawl_done_at")
        batch.drop_column("crawl_page")
