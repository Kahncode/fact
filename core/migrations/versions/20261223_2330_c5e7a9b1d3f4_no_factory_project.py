"""
no factory project: its row, its runs and its organization go; every project is of the organization `default`.

`docs/adr/2026-12-23-fact-never-computes-for-a-project.md`: fact runs nothing for a project on compute of its own. The
delete is a project delete as the API's (`fact.api.project_delete`): what its runs recorded first, then its runs, then
the project. Also `upgrade_restarts.claimed_at` and `projects.served_at` (an upgrade's restarts are asked for by each
project's own runners), and `projects.internal`, unused until now, is set for the projects its organization made internal.

Breaking: the older generation's API and control worker register the factory project again.

Revision ID: c5e7a9b1d3f4
Revises: d4b8e2f6a0c3
Create Date: 2026-12-23 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5e7a9b1d3f4"
down_revision: str | None = "d4b8e2f6a0c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
breaking = True

FACTORY, DEFAULT = "_factory", "default"  # the factory's project and organization share the name
PROJECTS = sa.table(
    "projects",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("organization_id", sa.Integer),
    sa.column("internal", sa.Boolean),
)
ORGANIZATIONS = sa.table("organizations", sa.column("id", sa.Integer), sa.column("name", sa.String))
RUNS = sa.table("runs", sa.column("id", sa.String), sa.column("project_id", sa.Integer))
# every column referencing a run, then every one referencing a project, `runs` first
OF_RUNS = (
    ("notifications", "run_id"),
    ("upgrade_restarts", "run_id"),
    ("run_outputs", "run_id"),
    ("steps", "run_id"),
    ("task_messages", "run_id"),
    ("pending_instructions", "run_id"),
    ("github_dispatches", "run_id"),
    ("run_tokens", "run_id"),
    ("run_exposures", "run_id"),
    ("run_scores", "run_id"),
    ("lost_runs", "run_id"),
    ("lost_runs", "restart_run_id"),
    ("benchmark_runs", "run_id"),
    ("pool_audit_log", "run_id"),
)
OF_PROJECT = (
    ("runs", "project_id"),
    ("notifications", "project_id"),
    ("pending_instructions", "project_id"),
    ("scorers", "project_id"),
    ("benchmark_points", "project_id"),
    ("benchmark_fills", "project_id"),
    ("benchmark_states", "project_id"),
    ("benchmark_tasks", "project_id"),
    ("project_access", "project_id"),
    ("audit_log", "project_id"),
    ("repositories", "project_id"),
)


def upgrade() -> None:
    op.add_column("upgrade_restarts", sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("projects", sa.Column("served_at", sa.DateTime(timezone=True), nullable=True))
    _delete_project()
    _delete_organization()


def _delete_project() -> None:
    """Delete the factory project: what its runs recorded, its runs, what else is its own, then its row."""
    project = sa.select(PROJECTS.c.id).where(PROJECTS.c.name == FACTORY)
    runs = sa.select(RUNS.c.id).where(RUNS.c.project_id.in_(project))
    for name, column in OF_RUNS:
        table = sa.table(name, sa.column(column))
        op.execute(sa.delete(table).where(table.c[column].in_(runs)))
    for name, column in OF_PROJECT:
        table = sa.table(name, sa.column(column))
        op.execute(sa.delete(table).where(table.c[column].in_(project)))
    for name in ("tasks", "prepared_sessions"):  # they name their project; after its runs, which reference its tasks
        table = sa.table(name, sa.column("project"))
        op.execute(sa.delete(table).where(table.c.project == FACTORY))
    op.execute(sa.delete(PROJECTS).where(PROJECTS.c.name == FACTORY))


def _delete_organization() -> None:
    """Give the factory organization's projects (a dev environment's) to `default`, marked internal, then delete it."""
    bind = op.get_bind()
    factory = bind.scalar(sa.select(ORGANIZATIONS.c.id).where(ORGANIZATIONS.c.name == FACTORY))
    if factory is None:
        return
    default = sa.select(ORGANIZATIONS.c.id).where(ORGANIZATIONS.c.name == DEFAULT)
    if bind.scalar(default) is None:
        op.execute(sa.insert(ORGANIZATIONS).values(name=DEFAULT))
    of_factory = sa.update(PROJECTS).where(PROJECTS.c.organization_id == factory)
    op.execute(of_factory.values(internal=True, organization_id=bind.scalar(default)))
    op.execute(sa.delete(ORGANIZATIONS).where(ORGANIZATIONS.c.id == factory))


def downgrade() -> None:
    op.drop_column("projects", "served_at")
    op.drop_column("upgrade_restarts", "claimed_at")
