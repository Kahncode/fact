"""
owner qualified names: rename `steps.kind`, `notifications.kind`, `run_outputs.kind` and `task_messages.author_kind`.

`docs/agents/naming.md`: a column says what it holds, qualified by its owner. `steps.executor` (what runs the step),
`notifications.notification_type`, `run_outputs.output_type`, `task_messages.author_type`. The values stay.

Breaking (it renames columns): an older generation's worker and API read the old names; `API_COMPAT` moves with it.

Revision ID: f0b2d4e6a8c1
Revises: e9a1c3d5f7b0
Create Date: 2026-12-02 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f0b2d4e6a8c1"  # pragma: allowlist secret
down_revision: str | None = "e9a1c3d5f7b0"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
breaking = True

# (table, old column, new column, its length), each a NOT NULL string
RENAMES = [
    ("steps", "kind", "executor", 20),
    ("notifications", "kind", "notification_type", 30),
    ("run_outputs", "kind", "output_type", 30),
    ("task_messages", "author_kind", "author_type", 20),
]


def upgrade() -> None:
    for table, old, new, length in RENAMES:
        with op.batch_alter_table(table, schema=None) as batch:
            batch.alter_column(
                old, new_column_name=new, existing_type=sa.String(length=length), existing_nullable=False
            )


def downgrade() -> None:
    for table, old, new, length in RENAMES:
        with op.batch_alter_table(table, schema=None) as batch:
            batch.alter_column(
                new, new_column_name=old, existing_type=sa.String(length=length), existing_nullable=False
            )
