"""
A project's scorers and their tasks (`fact.core.scorers`), kept from what its worker reports with each new version.

`keep_scorers` takes the scorers a version defines (`PUT .../repositories`, `scorers`, with its config version): a new
one gets its row and its *scorer task*, the internal task `fact:<project>/scorer-<name>` whose runs are its scoring runs
(`create_internal_task`, workflow `scorer-<name>`); a known one takes the reported `sample`, `batch` and version (a new
version starts a new series of scores); one no longer defined is marked deleted and its task closed, kept as history;
one defined again is restored and its task reopened. Never ready for the scheduler (`fact.api.mirror.compute`) and
never in the Tasks list (`fact.api.task_filter`).
"""

from collections.abc import Sequence

from fact.api.internal_tasks import create_internal_task
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Project
from fact.core.scorers import ScorerRow, ScorerSpec, scorer_task_name, scorer_workflow
from fact.core.tasks import internal_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

DELETED = "deleted"  # a deleted scorer's task's close reason


async def keep_scorers(session: AsyncSession, project: Project, specs: Sequence[ScorerSpec], version: str) -> None:
    """Create, update, delete or restore the project's scorers and their tasks as the version defines them; commits."""
    rows = {row.name: row for row in await session.scalars(select(ScorerRow).where(ScorerRow.project_id == project.id))}
    wanted = {spec.name: spec for spec in specs}
    for name, spec in wanted.items():
        row = rows.get(name)
        if row is None:
            row = ScorerRow(
                project_id=project.id, name=name, task_key=internal_key(project.name, scorer_task_name(name))
            )
            row.ranges = []
            session.add(row)
        row.sample, row.batch, row.version, row.deleted_at = spec.sample, spec.batch, version, None
        await session.commit()
        await _open_task(session, project.name, spec)
    for name, row in rows.items():
        if name not in wanted and row.deleted_at is None:
            row.deleted_at = utcnow()
            await _close_task(session, row.task_key)
            log.info("scorer_deleted", project=project.name, scorer=name)
    await session.commit()


async def _open_task(session: AsyncSession, project: str, spec: ScorerSpec) -> None:
    """Make the scorer's task, or reopen it once its scorer is defined again."""
    name = scorer_task_name(spec.name)
    task = await find(session, internal_key(project, name))
    if task is None:
        await create_internal_task(
            session,
            project,
            name,
            title=f"Scorer {spec.name}",
            body=f"The scoring runs of scorer `{spec.name}` (`.fact/scorers/`): each scores a batch of ended runs.",
            work_type="chore",
            priority="low",
            workflow=scorer_workflow(spec.name),
        )
        return
    if task.state != "open":
        task.state, task.close_reason, task.closed_at = "open", None, None
        await refresh(session, [task.key])
        await session.commit()


async def _close_task(session: AsyncSession, key: str) -> None:
    task = await find(session, key)
    if task is not None and task.state == "open":
        task.state, task.close_reason, task.closed_at = "closed", DELETED, utcnow()
        await refresh(session, [key])
