"""
project path: the projects table is the project registry, with the path of a project's local checkout, if any.

Additive: a nullable column; a project without one has no local checkout.

Revision ID: b1c2d3e4f5a6
Revises: a4781e504925
Create Date: 2026-11-29 01:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b1c2d3e4f5a6"  # pragma: allowlist secret
down_revision: str | None = "a4781e504925"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("path", sa.String(length=1000), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("path")
