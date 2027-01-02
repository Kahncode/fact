"""
harness pauses: a harness of a runner pool paused for its account's usage, apart from the pool's own pause.

`harness_pauses`: one row per pool and harness key (`fact.core.harness_pauses`).
`runs.slot_harnesses`: the harnesses the next session of a run asking for a slot can use.

Additive: one table and a nullable column.

Revision ID: c5a1e7d9b3f4
Revises: b7f1d3a9c5e2
Create Date: 2027-01-02 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5a1e7d9b3f4"
down_revision: str | None = "b7f1d3a9c5e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "harness_pauses",
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("harness", sa.String(length=500), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("set_by", sa.String(length=300), nullable=False),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("pool", "harness", name=op.f("pk_harness_pauses")),
    )
    op.add_column("runs", sa.Column("slot_harnesses", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "slot_harnesses")
    op.drop_table("harness_pauses")
