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
from fact.api.chat_choices import start_pick
from fact.api.dry_start import BenchmarkStart, DryStart, dry_bases, dry_input
from fact.api.forced_starts import with_forced
from fact.api.notification_resolve import run_created
from fact.api.planning_sessions import latest_draft
from fact.api.quiet import awaits_runner
from fact.api.results_rights import changes_files
from fact.api.route_start import routed_start
from fact.api.run_start import (
    run_input,
    run_number,
    workflow_type,
)
from fact.api.run_start_checks import refuse_dry_restart, release_for_restart
from fact.api.run_start_find import task_to_start
from fact.api.run_start_rows import RESERVE_ATTEMPTS, _mark_start_failed, _reserve, _route_trigger
from fact.api.start_pools import Prepared, start_pools
from fact.api.sync.catch_up import before_start
from fact.api.task_branches import start_handoff
from fact.api.temporal import connect_temporal
from fact.api.upgrade_hold import refuse_if_held, refuse_if_unserved
from fact.api.waiting_starts import WaitingStart, fill, put_back, wait, was_asked
from fact.core.activity_contract import workflow_queue
from fact.core.artifacts import ArtifactStore
from fact.core.benchmarks import Forced
from fact.core.builtin_workflows import builtin_queue
from fact.core.chat_questions import QuestionAnswer
from fact.core.conversation import RunInstruction
from fact.core.enums import StartedBy
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.run_links import run_link
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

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
    # the key of the pool it starts on; None: a restart, which waits for a slot, or a run that waits for a runner
    pool: str | None = None
    # its project is quiet, or was: the run starts once a runner serves the project again, its workflow ("") known then
    # (for the routes that start it, not in their answer)
    waiting: bool = Field(default=False, exclude=True)


async def start_task(  # noqa: PLR0913, PLR0915 - the start's options, each a keyword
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
    dry: DryStart | None = None,
    scores_runs: list[str] | None = None,
    benchmark: BenchmarkStart | None = None,
    choice: str | None = None,
    prepared: Prepared | None = None,
    forced: Forced | None = None,
    waiting: str | None = None,
    run_now: bool = False,
) -> RunStarted:
    """
    `POST /runs` without HTTP (`start_next` calls it directly); refusals raise `HTTPException`.

    With `plan`, the project's planning workflow runs on the task, a session task's only workflow. `user` is the person who
    starts it (`runs.started_by_user`), None for the scheduler or the factory itself; `author` names them on
    `body.instructions`. The run gets every instruction pending for the task (`fact.api.run_instructions`), and
    `opening_context` as `RunInput.opening_context` (AI edit's continuation of an open PR), and `message`, said by
    `author`, as `RunInput.resume_message` (a chat's message that resumes its draft: its first turn's prompt; `answers`, what it answers), and
    `choice`, the chat's pick among its step's choices (`fact.api.chat_choices.start_pick`, which refuses a bad one).
    Only a restart (`body.restart_of`) removes `fact:needs-human`, the hold its run's stop added; a planning start keeps
    the task's `task_held` too (`run_created`).
    `run_now`: a person's Run now, refused on a task held, an idea or not marked ready (`fact.api.run_now_rule`).

    A task naming no workflow is routed by its project's `route` hook (`fact.api.route_start`; `workflow` names one
    instead, an onboarding restart's), its trigger `restart` with `body.restart_of`, and its run started pinned to the version that routed it. `dry`: a dry run from its base SHAs (`fact.api.dry_start`), which
    gets no handoff note and is never restarted (`restart_of` refuses it); `scores_runs`, with `dry`, a scoring run of those runs (trigger `score`,
    `RunInput.scores_runs`, `fact.api.scoring_starts`); `benchmark`, with `dry`, a benchmark run of its point
    (trigger `benchmark`, `fact.api.benchmark_starts`): fresh, it takes none of the task's pending instructions, and
    gets the variant its comparison forces. `prepared`: the session prepared while its person typed, whose id and pool the
    run takes. `forced`: the variant Run on a task forces (`fact.api.forced_starts`). The run's pool is picked among
    its project's here (`fact.api.start_pools`), a restart's as it is granted its slot.

    A person's start in a quiet project catches it up from GitHub first (`fact.api.sync.catch_up`), and one that must
    be routed waits for a runner to serve the project (`fact.api.waiting_starts`), also once it woke and until one
    does. `waiting` is the run that waited, which waits again when Temporal does not take it.
    """
    settings: Settings = state.settings
    store: ArtifactStore = state.artifacts
    await refuse_if_held(session)  # the kill switch or a breaking upgrade: nothing starts, a person's start included
    await refuse_dry_restart(session, body.restart_of)
    by_hand = waiting is None and not body.scheduled and body.restart_of is None and dry is None
    if by_hand and body.project is not None:
        await before_start(state, session, body.project)
    found = await task_to_start(settings, session, body, plan=plan, workflow=workflow, run_now=run_now)
    found = await with_forced(session, found, forced=forced, benchmark=benchmark, restart_of=body.restart_of)
    start_pools(found)
    asked = WaitingStart(override_deps=body.override_deps, handoff=body.handoff)
    if by_hand and found.workflow is None and await awaits_runner(session, found.ref.name):
        run = await wait(settings, session, found, asked, user=user, author=author, instructions=body.instructions)
        name, reserved = found.ref.name, run.workflow_id
        return RunStarted(run_id=run.id, workflow_id=reserved, workflow_type="", project=name, waiting=True)
    await refuse_if_unserved(session, found.ref.name)
    # after the checks: a refusal needs no Temporal
    client = await connect_temporal(state.temporal, project_namespace(found.ref.name))
    restart = body.restart_of is not None
    trigger = _route_trigger(scheduled=body.scheduled, plan=plan, restart=restart)
    found, pool, pin = await routed_start(
        settings,
        session,
        client,
        found,
        scheduled=body.scheduled,
        trigger=trigger,
        within_cap=body.scheduled or dry is not None,
        prepared=prepared,
        waiting=waiting,
    )
    wf_type = workflow_type(found)
    picked = await start_pick(session, found.ref.name, wf_type, found.check.task.key, choice)
    bases = dry_bases(found, dry)
    if restart and found.check.task.needs_human:  # the hold the stop added (`docs/spec/upgrades.md`)
        await release_for_restart(settings, session, found)
    await session.commit()  # no lock is held from here: `_reserve` takes the task's, for its check and insert alone
    run_id = prepared.run_id if prepared else None
    again = asked if waiting else None  # what a start that waited waits with again when Temporal does not take it
    maybe_started = waiting is not None and await was_asked(session, waiting)
    for _ in range(RESERVE_ATTEMPTS):
        run = (
            await fill(session, waiting, found, wf_type, pool.name)
            if waiting
            else await _reserve(
                session,
                found,
                wf_type,
                scheduled=body.scheduled,
                plan=plan,
                restart=restart,
                user=user,
                dry=dry,
                scores=scores_runs,
                benchmark=benchmark,
                run_id=run_id,
                pool=None if restart else pool.name,
                author=author,
                instructions=body.instructions,  # pending until a start takes them: this one, or the next if it fails
            )
        )
        run_id = waiting = None  # a start Temporal refuses takes the next id
        given = [] if benchmark else await run_instructions.pending(session, run.project_id, run.task_key)
        wants_handoff = body.handoff and not found.scheduled and dry is None  # each scheduled or dry run is new work
        handoff, task_branch = await start_handoff(session, store, found, run, wanted=wants_handoff)
        draft = await latest_draft(session, run.project_id, run.task_key) if plan else None  # Resume planning
        link, started_by = run_link(settings, found.ref.name, run.id), StartedBy(run.started_by)
        number = run_number(run.workflow_id)
        said = RunInstruction(author=author, at=utcnow(), text=message, answers=list(answers)) if message else None
        spec = run_input(
            found,
            run.id,
            pool,
            link,
            handoff,
            started_by=started_by,
            number=number,
            idle_stop=settings.interactive.idle_stop,
            proposal=draft.proposal if draft else None,
            resumed_session=draft.saved if draft else None,
            task_branch=task_branch,
        ).model_copy(
            update={
                "instructions": [each.instruction for each in given],
                "opening_context": opening_context,
                "resume_message": said,
                "changes_files": plan and await changes_files(session, run.task_key),
                "scores_runs": list(scores_runs or []),
                "starts_without_slot": restart,
                **picked,
            }
        )
        spec = dry_input(spec, bases, dry)
        try:
            queue = builtin_queue(found.ref.name) if found.built_in else workflow_queue(found.ref.name)
            await client.start_workflow(wf_type, spec, id=run.workflow_id, task_queue=queue, **pin)
        except WorkflowAlreadyStartedError:
            if maybe_started:  # an earlier try timed out here and did reach Temporal: it is this run's workflow
                break
            await _mark_start_failed(
                session, run, found
            )  # the id is taken in Temporal only: keep it used, take the next
            continue
        except Exception as exc:
            await (put_back(session, run, again) if again else _mark_start_failed(session, run, found))
            if isinstance(exc, RPCError):
                raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Temporal refused the start: {exc}") from exc
            raise
        break
    else:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Workflow ids for {found.check.task.key} are taken in Temporal")
    await run_instructions.take(session, run, given)
    if dry is None:  # a dry run leaves a person's notifications alone: no real run of the task happened
        await run_created(session, run)  # the earlier runs' failures and usage waits no longer apply
    analytics_runs.run_started(session, run, pool)
    await session.commit()
    await _use_free_slot(session, run.pool, prepared)
    log.info("run_started", run_id=run.id, workflow_id=run.workflow_id, workflow_type=wf_type, handoff=handoff)
    return RunStarted(
        run_id=run.id,
        workflow_id=run.workflow_id,
        workflow_type=wf_type,
        project=found.ref.name,
        pool=run.pool,
    )


async def _use_free_slot(session: AsyncSession, pool: str | None, prepared: Prepared | None) -> None:
    """Count the start against its pool's free slots: not a restart's (no pool until its grant), nor a prepared one's (taken)."""
    if pool is not None and prepared is None:
        await capacity.take(session, pool, utcnow())
