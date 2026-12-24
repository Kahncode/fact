"""
runner harness sign-ins: how each harness a machine runs signs in, as its heartbeat says (`runner_heartbeats`).

`docs/spec/connecting-a-runner.md`, The heartbeat: `subscription`, `api key` or `missing`, never a value. It replaces
`missing_secrets`, which stays unused: dropping it would break. Additive: a nullable column.

Revision ID: e6a8c0d2f4b7
Revises: b3d5f7a9c1e4
Create Date: 2026-12-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6a8c0d2f4b7"
down_revision: str | None = "b3d5f7a9c1e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("runner_heartbeats", sa.Column("harness_sign_ins", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("runner_heartbeats", "harness_sign_ins")
