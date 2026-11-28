"""
run outputs and generic outcomes: what each run produced, recorded by its steps (a change set and its state, ...).

Run outcomes become generic: the change-set ones (`pr_opened`, `merged`, `closed`, `abandoned`) are now states of the
change set output, so stored runs that ended so read `succeeded`. Breaking: an older generation's workflows end runs
with outcomes the API no longer takes, so the follower stops every open run before upgrading.

Revision ID: a3d9e5c71b84
Revises: a9c5e1f37b64
Create Date: 2026-11-28 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3d9e5c71b84"  # pragma: allowlist secret
down_revision: str | None = "a9c5e1f37b64"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
breaking = True

CHANGE_SET_OUTCOMES = ("pr_opened", "merged", "closed", "abandoned")


def upgrade() -> None:
    op.create_table(
        "run_outputs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(length=32), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=True),
        sa.Column("pushed", sa.Boolean(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_outputs_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_outputs")),
        sa.UniqueConstraint("run_id", "key", name="uq_run_outputs_run_key"),
    )
    with op.batch_alter_table("run_outputs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_run_outputs_run_id"), ["run_id"], unique=False)
    runs = sa.table("runs", sa.column("outcome", sa.String))
    op.execute(runs.update().where(runs.c.outcome.in_(CHANGE_SET_OUTCOMES)).values(outcome="succeeded"))


def downgrade() -> None:
    with op.batch_alter_table("run_outputs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_run_outputs_run_id"))
    op.drop_table("run_outputs")
