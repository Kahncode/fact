"""
What a planning run reads of the task's own work: its last other run's branch and handoff note.

`docs/spec/planning-sessions.md`, An answer: the branch the task's last run that was no planning run worked on, and the
handoff note that run left.

A planning session works on a branch of its own (`fact.core.tasks.planning_branch`), never the task's, so it never
writes that run's code. Its workspace still has the task's branch, fetched as `origin/<branch>` (every clone copies the
remote's branches), and the planner's context names it (`fact.sdk.interactive_prompts.with_task_branch`): it reads the
code there, and a change the code needs goes into the instructions. The note is the one that run left, now that no
planning run writes the task's branch after it: it describes the branch as the planner finds it. A planning run's own
note is never given, the draft's memory being its saved session, conversation and proposal.
"""

import asyncio
from dataclasses import dataclass

from fact.api.run_start import FoundTask, latest_handoff, run_number
from fact.core.artifacts import ArtifactStore, handoff_key
from fact.core.enums import RunStatus, RunTrigger
from fact.core.models import Run
from fact.core.tasks import branch_name
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class TaskWork:
    """The branch the task's last run that was no planning run worked on, and its handoff note's key if it left one."""

    branch: str
    handoff_ref: str | None


async def task_work(
    session: AsyncSession, store: ArtifactStore, project_id: int, task_key: str, *, scheduled: bool
) -> TaskWork | None:
    """
    Return the task's last started run that was no planning run, as a planning run reads it; None when it has none.

    `scheduled`: a scheduled task, each of whose runs works on a branch of its own (`branch_name` with its number).
    """
    query = (
        select(Run.id, Run.workflow_id, Run.status)
        .where(Run.project_id == project_id, Run.task_key == task_key, Run.trigger != RunTrigger.PLAN)
        .where(Run.started_at.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    row = (await session.execute(query)).first()
    if row is None:
        return None
    run_id, workflow_id, run_status = row
    branch = branch_name(task_key, run_number(workflow_id) if scheduled else None)
    if run_status != RunStatus.FINISHED:
        return TaskWork(branch, None)
    key = handoff_key(run_id)
    return TaskWork(branch, key if await asyncio.to_thread(store.exists, key) else None)


async def start_handoff(
    session: AsyncSession, store: ArtifactStore, found: FoundTask, run: Run, *, wanted: bool
) -> tuple[str | None, str | None]:
    """
    Return the start's handoff note key and, for a planning run, the task's branch it reads (`RunInput.task_branch`).

    A planning run gets the note of the task's last run that was no planning run (`task_work`); any other run the
    task's latest note (`latest_handoff`) when `wanted`.
    """
    if found.planning:
        work = await task_work(session, store, run.project_id, run.task_key, scheduled=found.scheduled)
        return (work.handoff_ref, work.branch) if work else (None, None)
    if not wanted:
        return None, None
    return await latest_handoff(session, store, run.project_id, run.task_key), None
