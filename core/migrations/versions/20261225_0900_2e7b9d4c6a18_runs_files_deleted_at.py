"""
runs.files_deleted_at and runs.handoff_kept: when a run's files were deleted, and whether its handoff note was left.

`docs/spec/observability.md`, Retention. Additive: a nullable column, one with a server default, and the indexes the
task sync finds the runs due and the notes kept by.

Revision ID: 2e7b9d4c6a18
Revises: c8d2f6a41b07
Create Date: 2026-12-25 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2e7b9d4c6a18"
down_revision: str | None = "c8d2f6a41b07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.add_column(sa.Column("files_deleted_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("handoff_kept", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.create_index("ix_runs_files_deleted_at_ended_at", ["files_deleted_at", "ended_at"], unique=False)
        batch.create_index(batch.f("ix_runs_handoff_kept"), ["handoff_kept"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("runs", schema=None) as batch:
        batch.drop_index(batch.f("ix_runs_handoff_kept"))
        batch.drop_index("ix_runs_files_deleted_at_ended_at")
        batch.drop_column("handoff_kept")
        batch.drop_column("files_deleted_at")
