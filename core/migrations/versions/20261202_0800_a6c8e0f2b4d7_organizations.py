"""
organizations: table `organizations` and the nullable `projects.organization_id`, replacing `projects.internal`.

The API ensures the rows `_factory` and `default` at every start (`16-decisions.md`, Organizations are rows, not a UI).

Additive: a new table and a nullable column. `projects.internal` stays, unread and unwritten; dropping it is a later
breaking migration.

Revision ID: a6c8e0f2b4d7
Revises: f5b7c9d1e3a6
Create Date: 2026-12-02 08:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a6c8e0f2b4d7"  # pragma: allowlist secret
down_revision: str | None = "f5b7c9d1e3a6"  # pragma: allowlist secret
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "organization_id",
                sa.Integer(),
                sa.ForeignKey("organizations.id", name="fk_projects_organization_id_organizations"),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("projects", schema=None) as batch:
        batch.drop_column("organization_id")
    op.drop_table("organizations")
