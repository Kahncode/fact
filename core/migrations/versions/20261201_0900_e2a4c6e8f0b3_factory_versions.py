"""
factory versions: each factory SHA the API ran, when it became current and when it stopped (`factory_versions`).

Additive: a new table.

Revision ID: e2a4c6e8f0b3
Revises: d1f3a5c7e9b2
Create Date: 2026-12-01 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2a4c6e8f0b3"  # pragma: allowlist secret
down_revision: str | None = "d1f3a5c7e9b2"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "factory_versions",
        sa.Column("factory_sha", sa.String(length=40), nullable=False),
        sa.Column("fact_version", sa.String(length=32), nullable=False),
        sa.Column("current_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("factory_sha"),
    )


def downgrade() -> None:
    op.drop_table("factory_versions")
