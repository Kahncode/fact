"""
usage gate: the gate's last answer, shared by the API and the task sync process.

Neither calls the usage endpoint before the other's `next_call_at`.

Additive: a new table.

Revision ID: d6a2b8c04e17
Revises: c5f1a7b93d06
Create Date: 2026-11-28 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6a2b8c04e17"  # pragma: allowlist secret
down_revision: str | None = "c5f1a7b93d06"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "usage_gate",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("answer", sa.JSON(), nullable=False),
        sa.Column("stalls", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usage_gate")),
    )


def downgrade() -> None:
    op.drop_table("usage_gate")
