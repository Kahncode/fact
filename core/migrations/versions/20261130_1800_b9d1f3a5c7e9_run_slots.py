"""
run slots: whether a run holds a slot of its pool (`runs.holds_slot`), and when it asked for one (`wants_slot_at`).

Additive: a column with a server default (false; the API sets it at each start) and a nullable one. A run still going
at the upgrade (any status but finished) holds its slot: it stays on its pinned old build, which never records one, and
must still count against its pool's `max_concurrent_runs` until it ends.

Revision ID: b9d1f3a5c7e9
Revises: a8c0e2f4b6d8
Create Date: 2026-11-30 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9d1f3a5c7e9"  # pragma: allowlist secret
down_revision: str | None = "a8c0e2f4b6d8"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.add_column(sa.Column("holds_slot", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.add_column(sa.Column("wants_slot_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index(batch.f("ix_runs_holds_slot"), ["holds_slot"], unique=False)
    runs = sa.table("runs", sa.column("status", sa.String), sa.column("holds_slot", sa.Boolean))
    op.execute(runs.update().where(runs.c.status != "finished").values(holds_slot=True))


def downgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_index(batch.f("ix_runs_holds_slot"))
        batch.drop_column("wants_slot_at")
        batch.drop_column("holds_slot")
