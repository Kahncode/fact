"""The newest runs of some tasks, as a row of the Tasks page shows them (`TaskOut.last_run`, `last_work_run`)."""

from collections.abc import Collection, Mapping

from fact.api.run_outputs import outputs_by_run
from fact.api.task_chat_runs import last_work_runs, open_chat_runs, task_run
from fact.api.task_run_waits import run_waits
from fact.api.task_schemas import TaskRun
from fact.core.models import Project, Run
from fact.core.pool_pause import RunPause
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def last_runs(
    session: AsyncSession, project: str, keys: Collection[str], pauses: Mapping[str, RunPause]
) -> tuple[dict[str, TaskRun], dict[str, TaskRun]]:
    """
    Return the newest run of each of the project's tasks `keys`, and the newest not a chat's of each whose newest is one.

    Both by lower-cased task key; the newest with its PRs, where it is, what paused it (`pauses`, by run id) and its chat open
    (`fact.api.task_chat_runs`).
    """
    if not keys:
        return {}, {}
    scope = (Project.name == project, Run.task_key.in_(sorted(keys)))
    newest = (
        select(Run.task_key, func.max(Run.created_at).label("at"))
        .join(Project, Project.id == Run.project_id)
        .where(*scope)
        .group_by(Run.task_key)
        .subquery()
    )
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .join(newest, (newest.c.task_key == Run.task_key) & (newest.c.at == Run.created_at))
        .where(*scope)
        .order_by(Run.created_at, Run.id)
    )
    found = (await session.scalars(query)).all()
    outputs = await outputs_by_run(session, [r.id for r in found])
    waits = await run_waits(session, found)
    chats = await open_chat_runs(session, found)
    last = {r.task_key.lower(): task_run(r, outputs, waits, chats, pauses.get(r.id)) for r in found}
    return last, await last_work_runs(session, project, found)
