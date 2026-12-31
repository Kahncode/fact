"""
The failure cap's holds a run's end could not write (`fact.api.failure_cap`), written by the project's next pass.

A run's end tries its hold once, and what it needs may fail then: GitHub, the project's config, the API stopping. The
task then waits at the cap with no label, no notification and so no card to reschedule it from.
"""

from fact.api.failure_cap import hold_failure_capped
from fact.api.task_facts import run_held
from fact.core.models import MirroredTask
from sqlalchemy import func, select
from starlette.datastructures import State


async def hold_missed(state: State, project: str) -> list[str]:
    """Hold each task of the project at the failure cap whose hold is not written; return their keys."""
    async with state.sessions() as session:
        capped, _ = await run_held(session, state.settings.concurrency.max_failed_runs, [project])
        if not capped:
            return []
        query = select(MirroredTask.key).where(
            MirroredTask.project == project, func.lower(MirroredTask.key).in_(sorted(capped))
        )
        keys = (await session.scalars(query.order_by(MirroredTask.key))).all()
        return [key for key in keys if await hold_failure_capped(state.settings, session, project, key)]
