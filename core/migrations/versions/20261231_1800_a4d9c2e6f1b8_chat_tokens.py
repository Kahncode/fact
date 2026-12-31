"""
chat tokens: `api_tokens.run_id`, a chat's own token, and `chat_writers`, whose token its runner may ask for.

`docs/spec/chat-access.md`. Additive: a nullable column and a new table.

Revision ID: a4d9c2e6f1b8
Revises: e7b3c9a1d5f4
Create Date: 2026-12-31 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a4d9c2e6f1b8"
down_revision: str | None = "e7b3c9a1d5f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("api_tokens", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "run_id",
                sa.String(length=32),
                sa.ForeignKey("runs.id", name="fk_api_tokens_run_id_runs"),
                nullable=True,
            )
        )
        batch_op.create_index(batch_op.f("ix_api_tokens_run_id"), ["run_id"], unique=False)
    op.create_table(
        "chat_writers",
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("run_id", "user_id"),
    )


def downgrade() -> None:
    op.drop_table("chat_writers")
    with op.batch_alter_table("api_tokens", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_api_tokens_run_id"))
        batch_op.drop_column("run_id")
