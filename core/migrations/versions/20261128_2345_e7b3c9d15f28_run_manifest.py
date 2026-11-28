"""
run manifest: the workflow's stage manifest, recorded at the run's start, so the UI draws the graph of its version.

Additive: a nullable column; runs started before it have none.

Revision ID: e7b3c9d15f28
Revises: d6a2b8c04e17
Create Date: 2026-11-28 23:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7b3c9d15f28"  # pragma: allowlist secret
down_revision: str | None = "d6a2b8c04e17"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("manifest", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("manifest")
