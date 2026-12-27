"""
scorers.sample_read_*: how far a scorer's sample was applied (`fact.api.scorer_waits.advance_sample`).

Additive: nullable columns. A scorer without them starts from its creation.

Revision ID: f6c2a9e4d817
Revises: d3a6f8b1c9e5
Create Date: 2026-12-26 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f6c2a9e4d817"
down_revision: str | None = "d3a6f8b1c9e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("scorers", schema=None) as batch:
        batch.add_column(sa.Column("sample_read_rate", sa.Float(), nullable=True))
        batch.add_column(sa.Column("sample_read_ended_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("sample_read_run_id", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("sample_read_open", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("scorers", schema=None) as batch:
        batch.drop_column("sample_read_open")
        batch.drop_column("sample_read_run_id")
        batch.drop_column("sample_read_ended_at")
        batch.drop_column("sample_read_rate")
