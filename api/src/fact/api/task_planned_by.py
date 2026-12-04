"""
Which planning session planned a task (`08-planning.md`, Pause, abandon and continue: a task's page links it).

A planning run's commit records the tasks it created as its `tasks` output (`created`, key by ref); the task's page
names the latest planning run whose output created the task, with that run's task, the session's.
"""

from fact.api.task_schemas import PlannedBy
from fact.core.enums import OutputType, RunTrigger
from fact.core.models import Project, Run, RunOutputRow
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def _created(data: object) -> set[str]:
    """Return the keys a `tasks` output says its run created, lowercased; none when it is malformed."""
    created = data.get("created") if isinstance(data, dict) else None
    if not isinstance(created, dict):
        return set()
    return {key.lower() for key in created.values() if isinstance(key, str)}


async def planned_by(session: AsyncSession, project: str, task_key: str) -> PlannedBy | None:
    """Return the latest planning run of `project` that created `task_key`, with its session task; None if none did."""
    query = (
        select(Run.id, Run.task_key, RunOutputRow.data)
        .join(RunOutputRow, RunOutputRow.run_id == Run.id)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.trigger == RunTrigger.PLAN, RunOutputRow.output_type == OutputType.TASKS)
        .order_by(Run.created_at.desc(), Run.id)
    )
    wanted = task_key.lower()
    for run_id, session_key, data in (await session.execute(query)).all():
        if wanted in _created(data):
            return PlannedBy(run=run_id, task_key=session_key)
    return None
