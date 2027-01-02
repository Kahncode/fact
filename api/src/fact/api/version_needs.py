"""
Which harnesses a project's runs need, as its runners reported them with each version (`fact.core.harness_needs`).

`PUT /runner/projects/{project}/version-needs` (`fact.api.routers.runner_projects`) records what each workflow and scorer
of a version needs, the project's own version or that of fact's built-in workflows served for it: one row per build id
(`VersionNeeds`), as a run stays on its own version. A run's needs are its version's, else, while it has none yet, those
of the version reported last. A workflow no version reported needs nothing known: its runs go to any pool.

A task's workflow is chosen as it starts. `task_needs` reads what a waiting task needs from the workflow it names, or from
the one `route` last chose for it (`remember_route`), while neither the task nor the project's version changed since.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from fact.api.mirror import store as mirror_store
from fact.api.routing import Routed
from fact.core.harness_needs import HarnessOption, Needs, SessionNeed, WorkflowNeeds
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.version_models import VersionNeeds
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

MAX_WORKFLOWS = 200


class ReportedNeeds(BaseModel):
    version: str = Field(min_length=1, max_length=200)  # the build id its runs record (`runs.worker_version`)
    built_in: bool = False  # fact's built-in workflows, served for the project
    needs: list[WorkflowNeeds] = Field(max_length=MAX_WORKFLOWS)


@dataclass(frozen=True)
class RunVersion:
    """Whose needs a run has: its project's version, or that of the built-in workflows, by build id (None: the newest)."""

    project_id: int
    built_in: bool = False
    version: str | None = None


async def record_needs(session: AsyncSession, project: Project, body: ReportedNeeds) -> None:
    """Keep what the version's workflows need, as reported now; the caller commits."""
    said = {
        "built_in": body.built_in,
        "reported_at": utcnow(),
        "needs": [each.model_dump(mode="json") for each in body.needs],
    }
    row = await _row(session, project.id, body.version)
    if row is None:
        try:
            async with session.begin_nested():
                session.add(VersionNeeds(project_id=project.id, version=body.version, **said))
        except IntegrityError:  # another machine reported the version at the same moment: update the row that won
            row = await _row(session, project.id, body.version)
            if row is None:
                raise
        else:
            return
    for field, value in said.items():
        setattr(row, field, value)


async def _row(session: AsyncSession, project_id: int, version: str) -> VersionNeeds | None:
    query = select(VersionNeeds).where(VersionNeeds.project_id == project_id, VersionNeeds.version == version)
    return await session.scalar(query)


async def _newest(session: AsyncSession, project_id: int, *, built_in: bool) -> VersionNeeds | None:
    """Return the needs of the project's version a runner loaded last."""
    own = select(VersionNeeds).where(VersionNeeds.project_id == project_id, VersionNeeds.built_in.is_(built_in))
    return await session.scalar(own.order_by(VersionNeeds.reported_at.desc(), VersionNeeds.id.desc()).limit(1))


def _by_workflow(row: VersionNeeds | None) -> dict[str, WorkflowNeeds]:
    found = [WorkflowNeeds.model_validate(each) for each in row.needs] if row is not None else []
    return {each.workflow: each for each in found}


async def version_needs(session: AsyncSession, of: RunVersion) -> dict[str, WorkflowNeeds]:
    """Return what each workflow of the version needs, by name; the newest version's when it was never reported."""
    row = await _row(session, of.project_id, of.version) if of.version is not None else None
    return _by_workflow(row or await _newest(session, of.project_id, built_in=of.built_in))


async def workflow_needs(session: AsyncSession, of: RunVersion, workflow: str) -> WorkflowNeeds:
    """Return what `workflow` of the version needs: nothing when no runner reported it."""
    return (await version_needs(session, of)).get(workflow) or WorkflowNeeds(workflow=workflow)


async def run_needs(session: AsyncSession, run: Run, asked: SessionNeed | None = None) -> Needs:
    """
    Return what `run` needs of the pool it waits for: its workflow's needs, and its next session's.

    Those are the ones it just `asked` with, else those its slot request keeps (`runs.slot_harnesses`).
    """
    known = await workflow_needs(
        session, RunVersion(run.project_id, run.built_in, run.worker_version), run.workflow_type
    )
    return with_session(known.of(run.choice), asked or kept_session(run.slot_harnesses))


def kept_session(stored: list[Any] | None) -> SessionNeed | None:
    """Read `runs.slot_harnesses`."""
    return tuple(HarnessOption.model_validate(each) for each in stored) if stored else None


def with_session(needs: Needs, session: SessionNeed | None) -> Needs:
    """Return `needs` with one more session's, when it said what it can use."""
    return needs if session is None else (*needs, session)


async def needs_of(
    session: AsyncSession, versions: Collection[RunVersion]
) -> dict[RunVersion, dict[str, WorkflowNeeds]]:
    """Return `version_needs` of each distinct version."""
    return {of: await version_needs(session, of) for of in set(versions)}


async def remember_route(session: AsyncSession, task_key: str, routed: Routed) -> None:
    """Keep the workflow `route` chose for a task that cannot start yet, so what it waits for is known; commits."""
    if (row := await mirror_store.find(session, task_key)) is not None:
        row.routed_workflow, row.routed_build, row.routed_at = routed.workflow, routed.build_id, utcnow()
    await session.commit()


async def task_needs(session: AsyncSession, project: str, rows: Sequence[MirroredTask]) -> dict[str, Needs]:
    """Return what each of the project's tasks needs of a pool, by key; those whose workflow is not known are left out."""
    if not any(row.workflow or row.routed_workflow for row in rows):
        return {}
    project_id = await session.scalar(select(Project.id).where(Project.name == project))
    newest = await _newest(session, project_id, built_in=False) if project_id is not None else None
    if newest is None:
        return {}
    known = _by_workflow(newest)
    named = {row.key: row.workflow or _routed(row, newest.version) for row in rows}
    return {key: known[workflow].of() for key, workflow in named.items() if workflow in known}


def _routed(row: MirroredTask, version: str) -> str | None:
    """Return the workflow `route` last chose for the task; None when it or the project's version changed since."""
    changed = row.routed_at is None or (row.updated_at is not None and row.updated_at > row.routed_at)
    return None if changed or row.routed_build != version else row.routed_workflow
