"""A start's run row (`fact.api.routers.run_start`): reserved under the next free workflow id, kept when the start fails."""

from fact.api.mirror import store as mirror_store
from fact.api.run_start import FoundTask, next_run_number, run_experiments, workflow_id
from fact.api.schedule_switch import is_off
from fact.api.slots import clear
from fact.core.enums import RunOutcome, RunStatus, RunTrigger, StartedBy
from fact.core.experiments import dump
from fact.core.model_columns import new_id
from fact.core.models import Project, Run
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

RESERVE_ATTEMPTS = 3


def _trigger(*, scheduled: bool, plan: bool) -> RunTrigger:
    if plan:
        return RunTrigger.PLAN
    return RunTrigger.SCHEDULER if scheduled else RunTrigger.MANUAL


async def _reserve(  # noqa: PLR0913 - the run's fields
    session: AsyncSession,
    found: FoundTask,
    wf_type: str,
    *,
    scheduled: bool,
    plan: bool,
    user: int | None,
    dry: bool = False,
) -> Run:
    """
    Insert the run as `queued` under the next free workflow id; its first activity updates this row.

    The same commit clears a scheduled task's due marker: this run consumes its fire.
    """
    project = await session.scalar(select(Project).where(Project.name == found.ref.name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {found.ref.name} is not in the database")
    task = found.check.task
    mirrored = await mirror_store.find(session, task.key)  # its row, once the mirror has it
    for _ in range(RESERVE_ATTEMPTS):
        wf_id = workflow_id(task.key, await next_run_number(session, task.key))
        run_id = new_id()
        run = Run(
            id=run_id,
            workflow_id=wf_id,
            project_id=project.id,
            task_key=task.key,
            workflow_type=wf_type,
            status=RunStatus.QUEUED,
            complexity=task.complexity,
            trigger=_trigger(scheduled=scheduled, plan=plan),
            started_by=StartedBy.SCHEDULER if scheduled else StartedBy.PERSON,
            started_by_user=user,
            experiments=dump(run_experiments(found, run_id)),  # the same assignment `run_input` passes
            task_id=mirrored.id if mirrored else None,
            for_project_id=await _project_id(session, found.works_for),
            dry=dry,
        )
        session.add(run)
        if mirrored is not None and is_internal(task.key):
            mirrored.due_since = None
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()  # another start took this number: take the next one
            continue
        return run
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve a workflow id for {task.key}")


async def _project_id(session: AsyncSession, ref: ProjectRef | None) -> int | None:
    """Return the id of the project a run works for (`Run.for_project_id`), None for none."""
    if ref is None:
        return None
    return await session.scalar(select(Project.id).where(Project.name == ref.name))


async def _mark_start_failed(session: AsyncSession, run: Run, found: FoundTask) -> None:
    """
    Keep the row, finished and failed, so its workflow id stays used; a scheduled task's fire is due again.

    A start that timed out may still have reached Temporal: its first activity then finds this row and updates it.
    """
    run.status = RunStatus.FINISHED
    run.outcome = RunOutcome.FAILED
    clear(run)  # it never ran: its slot is free at once
    row = await session.get(MirroredTask, run.task_id) if run.task_id is not None else None
    if row is not None and found.due_since is not None and row.due_since is None and not is_off(row):
        row.due_since = found.due_since  # the run never started: it consumed no fire (none while switched off)
    await session.commit()
