"""
runner connections: a pool token bound to its machine, what a heartbeat says, and a person's pause without end.

A pool token is one runner (`docs/spec/19-cloud.md`, Connecting a runner): `pool_tokens.machine_id`, set by its first
heartbeat. Each heartbeat row keeps the runs holding a slot on that machine, the runner's fact version and the secrets
its project's harnesses reference that it lacks (`runner_heartbeats.runs`, `version`, `missing_secrets`). A person's
pool pause has no end: `pool_pauses.no_end`, a flag beside `paused_until`, which stays NOT NULL (altering its
nullability would be breaking) and holds a far future for such a pause, so a reader that predates the flag still sees
the pool paused.

Additive: nullable columns, and a NOT NULL flag with a server default.

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1f3b5d8
Create Date: 2026-12-10 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d0f2a4c6e9"
down_revision: str | None = "a7c9e1f3b5d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("pool_tokens", schema=None) as batch:
        batch.add_column(sa.Column("machine_id", sa.String(length=200), nullable=True))
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.add_column(sa.Column("version", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("runs", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("missing_secrets", sa.JSON(), nullable=True))
    with op.batch_alter_table("pool_pauses", schema=None) as batch:
        batch.add_column(sa.Column("no_end", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("pool_pauses", schema=None) as batch:
        batch.drop_column("no_end")
    with op.batch_alter_table("runner_heartbeats", schema=None) as batch:
        batch.drop_column("missing_secrets")
        batch.drop_column("runs")
        batch.drop_column("version")
    with op.batch_alter_table("pool_tokens", schema=None) as batch:
        batch.drop_column("machine_id")
