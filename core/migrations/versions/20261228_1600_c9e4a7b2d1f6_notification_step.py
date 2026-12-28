"""
notification step: the step a `secret_scrubbed` notification came from, which its run link opens.

Additive: the nullable `notifications.step_id`.

Revision ID: c9e4a7b2d1f6
Revises: a4c7e1b9d350
Create Date: 2026-12-28 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e4a7b2d1f6"
down_revision: str | None = "a4c7e1b9d350"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("step_id", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "step_id")
