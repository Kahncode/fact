"""
run pools: a run records the pool its slot is in, chosen at each grant, and a step the pool and machine it ran on.

`docs/adr/2026-12-23-a-projects-runs-use-all-its-pools-by-priority.md`. `runs.pool` is what each pool's cap counts,
`prepared_sessions.pool` the pool a chat was prepared on, and `pool_grants` when each pool was last given a run, for a
turn between pools of equal priority.

Revision ID: b3d5f7a9c1e4
Revises: a1c3e5b7d9f2
Create Date: 2026-12-23 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3d5f7a9c1e4"
down_revision: str | None = "a1c3e5b7d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pool_grants",
        sa.Column("pool", sa.String(length=200), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("pool", name=op.f("pk_pool_grants")),
    )
    op.add_column("runs", sa.Column("pool", sa.String(length=200), nullable=True))
    op.add_column("steps", sa.Column("pool", sa.String(length=200), nullable=True))
    op.add_column("steps", sa.Column("machine_id", sa.String(length=200), nullable=True))
    op.add_column("prepared_sessions", sa.Column("pool", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("prepared_sessions", "pool")
    op.drop_column("steps", "machine_id")
    op.drop_column("steps", "pool")
    op.drop_column("runs", "pool")
    op.drop_table("pool_grants")
