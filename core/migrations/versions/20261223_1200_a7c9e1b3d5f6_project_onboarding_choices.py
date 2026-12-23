"""
project onboarding choices: `projects.onboarding_choices`, New project's choices on the project itself.

`docs/spec/onboarding.md`: a project's setup is the person's own agent, from a prompt the page gives, so there is no
setup task to hold the choices; the starter `project.yaml` of that prompt is written from the project's. Additive: a
nullable column.

Revision ID: a7c9e1b3d5f6
Revises: f2a4c6e8b0d1
Create Date: 2026-12-23 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c9e1b3d5f6"
down_revision: str | None = "f2a4c6e8b0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("onboarding_choices", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "onboarding_choices")
