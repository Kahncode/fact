"""
config pushes: the head of the last `push` to a project's home default branch and to its repository base's ref.

With GitHub webhooks on, the worker's config round compares these instead of asking GitHub with `git ls-remote`.
Additive: nullable columns.

Revision ID: b6d8f0a2c4e7
Revises: a5c7e9b1d3f6
Create Date: 2026-12-13 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d8f0a2c4e7"
down_revision: str | None = "a5c7e9b1d3f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("home_pushed_sha", sa.String(40)),
    ("home_pushed_at", sa.DateTime(timezone=True)),
    ("base_repo", sa.String(200)),
    ("base_ref", sa.String(255)),
    ("base_pushed_sha", sa.String(40)),
    ("base_pushed_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    for name, column_type in COLUMNS:
        op.add_column("projects", sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("projects", name)
