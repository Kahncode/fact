"""
Whether a results chat changes `.fact/` now (`docs/spec/experiments.md`, A chat on the results).

It does once a person took an ending that changes it (Ship, Try on live runs, Drop), recorded as its run's `ending`
output. From then on only the project's admins act on it, as on an AI edit, whoever opened it
(`fact.api.auth.resolvers`), and each new run of it may change files from its first turn (`RunInput.changes_files`).
"""

from fact.core.models import Run, RunOutputRow
from fact.core.results_endings import CHANGES, ENDING_KEY
from fact.core.tasks import is_results_chat_task
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def changes_files(session: AsyncSession, task_key: str) -> bool:
    """Whether a run of results chat `task_key` holds an ending that changes `.fact/`; False for any other task."""
    if not is_results_chat_task(task_key):
        return False
    query = (
        select(RunOutputRow.id)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(func.lower(Run.task_key) == task_key.lower())
        .where(RunOutputRow.key == ENDING_KEY, RunOutputRow.state.in_(CHANGES))
        .limit(1)
    )
    return await session.scalar(query) is not None
