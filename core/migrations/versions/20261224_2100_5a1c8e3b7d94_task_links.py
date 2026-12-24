"""
task_links: what each mirrored task names (its parent, sub-issues, blockers, `Depends on`), indexed both ways.

`docs/spec/task-mirror.md`, What it holds. Additive: a new table, filled as each task is next read. It replaces
`tasks.sub_issues`, `tasks.blockers` and `tasks.depends_on`, left in place.

Revision ID: 5a1c8e3b7d94
Revises: 4b8d1f7a3e62
Create Date: 2026-12-24 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5a1c8e3b7d94"
down_revision: str | None = "4b8d1f7a3e62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "task_links",
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("link_type", sa.String(length=20), nullable=False),
        sa.Column("named_key", sa.String(length=300), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_task_links_task_id_tasks"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("task_id", "link_type", "named_key", name=op.f("pk_task_links")),
    )
    op.create_index("ix_task_links_named_key_lower", "task_links", [sa.text("lower(named_key)")], unique=False)


def downgrade() -> None:
    op.drop_table("task_links")
