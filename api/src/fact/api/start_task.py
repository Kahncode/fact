"""
Start the project's workflow for a task: `start_task`, for `POST /api/v1/runs` (`fact.api.routers.run_now`) and `start_next`.

`start_task` with `plan` starts the project's planning workflow (`workflows.plan`) instead, the run's trigger `plan`:
Plan, New task and Continue (`fact.api.routers.planning`). A planning session task runs nothing else, so `POST /runs`
refuses one. A planning run continuing an uncommitted session gets its stored proposal (`RunInput.proposal`). An AI edit's
session task (`fact:<project>/edit-<n>`) runs its own workflow, the built-in `edit`, as its planning: a built-in
workflow's run goes to the project's `builtin-<project>` queue (`fact.core.builtin_workflows`), recorded `built_in`.

A scheduled task's start, by the scheduler or Run now, consumes its fire: the transaction that records the run clears
its due marker (`due_since`), and a start that never reached Temporal gives it back. The scheduler starts one only
while it is due.

Every start takes the task's pending instructions for its next run (`fact.api.run_instructions`), a Run now's own
`instructions` stored first: the run gets them in `RunInput.instructions`, and they are taken only once Temporal took it.
"""

from collections.abc import Sequence

from fact.api import analytics_runs, capacity, run_instructions
from fact.api.dry_start import BenchmarkStart, DryStart, dry_bases
from fact.api.forced_starts import with_forced
from fact.api.notification_resolve import run_created
from fact.api.quiet import awaits_runner
from fact.api.route_start import pin, routed_start
from fact.api.run_start import FoundTask, workflow_type
from fact.api.run_start_checks import refuse_dry_restart, release_for_restart
from fact.api.run_start_find import task_to_start
from fact.api.run_start_rows import _route_trigger
from fact.api.start_launch import Launched, launch
from fact.api.start_options import RoutedStart, StartOptions
from fact.api.start_placement import place
from fact.api.start_pools import Prepared, start_pools
from fact.api.sync.catch_up import before_start
from fact.api.temporal import connect_temporal
from fact.api.upgrade_hold import refuse_if_held, refuse_if_unserved
from fact.api.waiting_starts import wait
from fact.core.benchmarks import Forced
from fact.core.chat_files import ChatFile
from fact.core.chat_questions import QuestionAnswer
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.temporal_namespaces import project_namespace
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


class RunStart(BaseModel):
    task_key: str
    project: str | None = None
    override_deps: bool = False
    # the scheduler's start (`started_by` `scheduler`; any other but a restart is a person's): 409 unless the scheduler
    # may still start it (`scheduler_refusal`)
    scheduled: bool = False
    # false: the new run gets no handoff note, as after a forced stop (its last run wrote none, and an older run's note
    # predates the work it pushed)
    handoff: bool = True
    # a person's instructions for this run (Run now): stored pending with the run's row, which takes them with any
    # a release left (`fact.api.run_instructions`)
    instructions: str = Field(default="", max_length=run_instructions.INSTRUCTIONS_MAX_CHARS)
    # fact's own restart of this run of the task (a lost run, an upgrade's), no person's start: a pause and the budget
    # hold it, and it waits for a slot. It forces the variant that run had forced (`fact.api.forced_starts`)
    restart_of: str | None = Field(default=None, max_length=32)


class RunStarted(BaseModel):
    run_id: str
    workflow_id: str
    workflow_type: str
    project: str
    # the key of the pool it starts on; None: a restart, a run no pool has the harnesses for or one whose one pool takes
    # none now, which wait for a slot, or one that waits for a runner
    pool: str | None = None
    # its project is quiet, or was: the run starts once a runner serves the project again, its workflow ("") known then
    # (for the routes that start it, not in their answer)
    waiting: bool = Field(default=False, exclude=True)


async def start_task(  # noqa: PLR0913 - the start's options, each a keyword
    state: State,
    body: RunStart,
    session: AsyncSession,
    *,
    plan: bool = False,
    user: int | None = None,
    author: str = "",
    opening_context: str = "",
    workflow: str | None = None,
    message: str = "",
    answers: Sequence[QuestionAnswer] = (),
    files: Sequence[ChatFile] = (),
    dry: DryStart | None = None,
    scores_runs: list[str] | None = None,
    benchmark: BenchmarkStart | None = None,
    choice: str | None = None,
    prepared: Prepared | None = None,
    forced: Forced | None = None,
    kept_pool: str | None = None,
    waiting: str | None = None,
    run_now: bool = False,
) -> RunStarted:
    """`POST /runs` without HTTP; refusals raise `HTTPException`. `StartOptions` says what each option does."""
    options = StartOptions(
        body=body,
        plan=plan,
        user=user,
        author=author,
        opening_context=opening_context,
        workflow=workflow,
        message=message,
        answers=answers,
        files=files,
        dry=dry,
        scores_runs=scores_runs,
        benchmark=benchmark,
        choice=choice,
        prepared=prepared,
        forced=forced,
        kept_pool=kept_pool,
        waiting=waiting,
        run_now=run_now,
    )
    found = await _find(state, session, options)
    if options.by_hand and found.workflow is None and await awaits_runner(session, found.ref.name):
        return await _wait_for_runner(state, session, options, found)
    start = await _route(state, session, options, found)
    launched = await launch(state, session, options, start)
    return await _settle(session, options, start, launched)


async def _find(state: State, session: AsyncSession, options: StartOptions) -> FoundTask:
    """
    Find the task to start, with the variant its start forces; refuse what needs no Temporal to be refused.

    A person's start in a quiet project catches it up from GitHub first (`fact.api.sync.catch_up`).
    """
    body = options.body
    await refuse_if_held(session)  # the kill switch or a breaking upgrade: nothing starts, a person's start included
    await refuse_dry_restart(session, body.restart_of)
    if options.by_hand and body.project is not None:
        await before_start(state, session, body.project)
    found = await task_to_start(
        state.settings, session, body, plan=options.plan, workflow=options.workflow, run_now=options.run_now
    )
    found = await with_forced(
        session,
        found,
        forced=options.forced,
        benchmark=options.benchmark,
        restart_of=body.restart_of,
        kept_pool=options.kept_pool,
    )
    start_pools(found)
    return found


async def _wait_for_runner(state: State, session: AsyncSession, options: StartOptions, found: FoundTask) -> RunStarted:
    """Reserve the run of a start that must be routed while no runner serves its project (`fact.api.waiting_starts`)."""
    run = await wait(
        state.settings,
        session,
        found,
        options.asked,
        user=options.user,
        author=options.author,
        instructions=options.body.instructions,
    )
    return RunStarted(
        run_id=run.id, workflow_id=run.workflow_id, workflow_type="", project=found.ref.name, waiting=True
    )


async def _route(state: State, session: AsyncSession, options: StartOptions, found: FoundTask) -> RoutedStart:
    """
    Refuse what only shows now, route the task (`fact.api.route_start`) and place its run (`fact.api.start_placement`).

    It ends the transaction. Only a restart removes `fact:needs-human`, the hold its run's stop added (`docs/spec/upgrades.md`).
    """
    body, name = options.body, found.ref.name
    await refuse_if_unserved(session, name)
    # after the checks: a refusal needs no Temporal
    client = await connect_temporal(state.temporal, project_namespace(name))
    found, loads, routed = await routed_start(
        state.settings,
        session,
        client,
        found,
        scheduled=body.scheduled,
        trigger=_route_trigger(scheduled=body.scheduled, plan=options.plan, restart=options.restart),
        within_cap=body.scheduled or options.dry is not None,
        waiting=options.waiting,
    )
    placed = await place(session, found, loads, options, routed)
    bases = dry_bases(found, options.dry)
    if options.restart and found.check.task.needs_human:
        await release_for_restart(state.settings, session, found)
    await session.commit()  # no lock is held from here: `_reserve` takes the task's, for its check and insert alone
    return RoutedStart(
        client=client,
        found=found,
        workflow_type=workflow_type(found),
        placed=placed,
        pin=pin(found, routed),
        bases=bases,
    )


async def _settle(session: AsyncSession, options: StartOptions, start: RoutedStart, launched: Launched) -> RunStarted:
    """Record what a start Temporal took changes: its instructions taken, earlier notifications resolved, a slot used."""
    run = launched.run
    await run_instructions.take(session, run, launched.given)
    if options.dry is None:  # a dry run leaves a person's notifications alone: no real run of the task happened
        await run_created(session, run)  # the earlier runs' failures and usage waits no longer apply
    analytics_runs.run_started(session, run, start.placed.pool)
    await session.commit()
    await _use_free_slot(session, run.pool, options.prepared)
    wf_type = start.workflow_type
    log.info("run_started", run_id=run.id, workflow_id=run.workflow_id, workflow_type=wf_type, handoff=launched.handoff)
    return RunStarted(
        run_id=run.id,
        workflow_id=run.workflow_id,
        workflow_type=wf_type,
        project=start.found.ref.name,
        pool=run.pool,
    )


async def _use_free_slot(session: AsyncSession, pool: str | None, prepared: Prepared | None) -> None:
    """
    Count the start against its pool's free slots.

    Not one that waits for its slot (no pool until its grant), nor one on its prepared session's pool, whose workspace
    has its slot: a prepared chat whose pick needs another pool takes one there.
    """
    if pool is not None and (prepared is None or prepared.pool != pool):
        await capacity.take(session, pool, utcnow())
