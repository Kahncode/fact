"""A start's run row (`fact.api.start_task`): reserved under the next free workflow id, kept when the start fails."""

from typing import Any

from fact.api import run_instructions
from fact.api.dry_start import BenchmarkStart, DryStart
from fact.api.mirror import store as mirror_store
from fact.api.pool_loads import record_grant
from fact.api.run_start import FoundTask, next_run_number, run_experiments, workflow_id
from fact.api.run_start_checks import refuse_active
from fact.api.schedule_switch import is_off
from fact.api.slots import clear
from fact.api.task_start_lock import lock_task_start
from fact.core.benchmarks import BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger, StartedBy
from fact.core.experiments import dump
from fact.core.hooks import RouteTrigger
from fact.core.model_columns import new_id, utcnow
from fact.core.models import Project, Run
from fact.core.score_models import ScoringRunTarget
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

RESERVE_ATTEMPTS = 3


def _trigger(*, scheduled: bool, plan: bool, restart: bool) -> RunTrigger:
    return RunTrigger(_route_trigger(scheduled=scheduled, plan=plan, restart=restart))


def _background_trigger(scores: list[str] | None, benchmark: BenchmarkStart | None) -> RunTrigger | None:
    """Return a background run's trigger: `score` for a scoring run, `benchmark` for a benchmark run; None for another."""
    if scores is not None:
        return RunTrigger.SCORE
    return RunTrigger.BENCHMARK if benchmark is not None else None


def _route_trigger(*, scheduled: bool, plan: bool, restart: bool) -> RouteTrigger:
    """Say what started the run, as the `route` hook reads it (`TaskInfo.trigger`)."""
    if restart:
        return "restart"
    if plan:
        return "plan"
    return "scheduler" if scheduled else "manual"


async def _reserve(  # noqa: PLR0913 - the run's fields
    session: AsyncSession,
    found: FoundTask,
    wf_type: str,
    *,
    scheduled: bool,
    plan: bool,
    restart: bool,
    user: int | None,
    dry: DryStart | None = None,
    scores: list[str] | None = None,
    benchmark: BenchmarkStart | None = None,
    run_id: str | None = None,
    pool: str | None = None,
    choice: str | None = None,
    waiting_start: dict[str, Any] | None = None,
    author: str = "",
    instructions: str = "",
) -> Run:
    """
    Insert the run as `queued` under the next free workflow id; its first activity updates this row.

    409 when the task has an active run of the same sort. The check and the insert are one step: both are under the task's lock
    (`fact.api.task_start_lock`), which this function's commit or rollback ends. The caller's transaction must be
    committed already.

    `instructions`: a person's, `author`'s, for this run, stored pending in the same commit: a refused start leaves none.

    `run_id`: the id it takes, a prepared chat's (`fact.api.prepared_sessions`); a new one when it is taken.

    `pool`: the key of the pool whose slot it takes; None for a run that holds none yet and asks for one, which
    `start_next` grants in the pool that takes it: a restart, a start no pool has the harnesses for, or one whose one
    pool takes none now. `choice`: the one a chat runs on, among its step's.

    `restart`: fact's own start in place of a run it stopped or lost, so the factory's, as the scheduler's are.

    `scores`: a scoring run's scored runs, its trigger `score` (`fact.core.scorers`), started by the scheduler.
    `waiting_start`: the start waits for a runner to serve its project (`fact.api.waiting_starts`), holding no slot.
    `benchmark`: a benchmark run's point and comparison, recorded beside it (`BenchmarkRun`), its trigger `benchmark`.
    """
    project = await session.scalar(select(Project).where(Project.name == found.ref.name))
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {found.ref.name} is not in the database")
    task = found.check.task
    mirrored = await mirror_store.find(session, task.key)  # its row, once the mirror has it
    # read once: a retry's rollback expires both rows
    project_id, task_id = project.id, mirrored.id if mirrored else None
    reserved = run_id
    by_factory = scheduled or restart or scores is not None or benchmark is not None
    for _ in range(RESERVE_ATTEMPTS):
        run_id, reserved = reserved or new_id(), None
        await _claim(session, found, project_id)
        await run_instructions.add(session, found.ref.name, task.key, author, instructions)
        run = Run(
            id=run_id,
            workflow_id=workflow_id(task.key, await next_run_number(session, task.key)),
            project_id=project_id,
            task_key=task.key,
            workflow_type=wf_type,
            status=RunStatus.QUEUED,
            complexity=task.complexity,
            trigger=_background_trigger(scores, benchmark) or _trigger(scheduled=scheduled, plan=plan, restart=restart),
            started_by=StartedBy.SCHEDULER if by_factory else StartedBy.PERSON,
            started_by_user=user,
            experiments=dump(run_experiments(found, run_id)),  # the same assignment `run_input` passes
            forced_experiment=found.forced.experiment if found.forced else None,
            forced_variant=found.forced.variant if found.forced else None,
            kept_pool=found.kept_pool,
            task_id=task_id,
            built_in=found.built_in,
            dry=dry is not None,
            scores_runs=scores,
            holds_slot=pool is not None,
            waiting_start=waiting_start,
            wants_slot_at=utcnow() if pool is None and waiting_start is None else None,
            pool=pool,
            choice=choice,
        )
        session.add(run)
        if mirrored is not None and is_internal(task.key):  # this run consumes a scheduled task's fire
            mirrored.due_since = None
        try:
            await session.flush()  # a number already taken fails here, before what goes beside the run
            if pool is not None:
                await record_grant(session, pool, utcnow())
            if benchmark is not None:
                session.add(
                    BenchmarkRun(
                        run_id=run_id,
                        point_id=benchmark.point_id,
                        scorers=list(benchmark.scorers),
                        comparison_id=benchmark.comparison_id,
                    )
                )
            session.add_all([ScoringRunTarget(scoring_run_id=run_id, run_id=scored) for scored in scores or []])
            await session.commit()
        except IntegrityError:
            await session.rollback()  # another start took this number: take the next one
            continue
        return run
    raise HTTPException(status.HTTP_409_CONFLICT, f"Could not reserve a workflow id for {task.key}")


async def _claim(session: AsyncSession, found: FoundTask, project_id: int) -> None:
    """Take the task's start lock, then refuse (409) a task with an active run of the same sort, the lock let go."""
    await lock_task_start(session, project_id, found.check.task.key)
    try:
        await refuse_active(session, found)
    except HTTPException:
        await session.rollback()
        raise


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
