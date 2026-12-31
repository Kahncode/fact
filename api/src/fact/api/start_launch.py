"""
Launch a routed start (`fact.api.start_task`): reserve its run, build its input and start its workflow in Temporal.

The run's row is committed before Temporal is asked, so a workflow of a run always has its row. A start Temporal does
not take keeps its row, finished and failed, and so its workflow id; one that waited for a runner waits again.
"""

from dataclasses import dataclass

from fact.api import run_instructions
from fact.api.chat_uploads import attached_before, store_with_run
from fact.api.dry_start import dry_input
from fact.api.planning_sessions import latest_draft
from fact.api.run_start import run_input, run_number
from fact.api.run_start_rows import RESERVE_ATTEMPTS, _mark_start_failed, _reserve
from fact.api.start_options import RoutedStart, StartOptions
from fact.api.task_branches import start_handoff
from fact.api.waiting_starts import fill, put_back, was_asked
from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue
from fact.core.conversation import RunInstruction
from fact.core.enums import StartedBy
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.run_links import run_link
from fact.core.saved_sessions import SavedSession
from fact.core.settings import Settings
from fact.core.types import RunInput
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError


@dataclass(frozen=True)
class Launched:
    """A run Temporal took, the pending instructions its input gives it, and the run whose handoff note it reads."""

    run: Run
    given: list[run_instructions.Pending]
    handoff: str | None


async def launch(state: State, session: AsyncSession, options: StartOptions, start: RoutedStart) -> Launched:
    """Start the run under the next workflow id Temporal does not know yet; 409 when each one tried is taken."""
    maybe_started = options.waiting is not None and await was_asked(session, options.waiting)
    for attempt in range(RESERVE_ATTEMPTS):
        run = await _reserve_run(session, options, start, first=attempt == 0)
        given = [] if options.benchmark else await run_instructions.pending(session, run.project_id, run.task_key)
        spec = await _build_input(state, session, options, start, run)
        spec = spec.model_copy(update={"instructions": [each.instruction for each in given]})
        # an id taken by an earlier try that timed out here and did reach Temporal is this run's workflow
        if await _start_in_temporal(state, session, options, start, run, spec) or maybe_started:
            return Launched(run=run, given=given, handoff=spec.handoff_run_id)
        await _mark_start_failed(session, run, start.found)  # the id is taken in Temporal only: keep it used
    key = start.found.check.task.key
    raise HTTPException(status.HTTP_409_CONFLICT, f"Workflow ids for {key} are taken in Temporal")


async def _reserve_run(session: AsyncSession, options: StartOptions, start: RoutedStart, *, first: bool) -> Run:
    """
    Commit the start's run, `queued`: the one that waited, filled, else a new one.

    Only the `first` try takes the run that waited or the prepared session's id: Temporal refused that run's.
    """
    if first and options.waiting:
        return await fill(session, options.waiting, start.found, start.workflow_type, start.placed)
    return await _reserve(
        session,
        start.found,
        start.workflow_type,
        scheduled=options.body.scheduled,
        plan=options.plan,
        restart=options.restart,
        user=options.user,
        dry=options.dry,
        scores=options.scores_runs,
        benchmark=options.benchmark,
        run_id=options.prepared.run_id if first and options.prepared else None,
        pool=None if start.placed.waits else start.placed.pool.name,
        choice=start.placed.choice,
        author=options.author,
        instructions=options.body.instructions,  # pending until a start takes them: this one, or the next if it fails
    )


async def _build_input(
    state: State, session: AsyncSession, options: StartOptions, start: RoutedStart, run: Run
) -> RunInput:
    """Build the run's workflow input, but for its instructions."""
    settings: Settings = state.settings
    found = start.found
    # each scheduled or dry run is new work
    wants_handoff = options.body.handoff and not found.scheduled and options.dry is None
    handoff, task_branch = await start_handoff(session, found, run, wanted=wants_handoff)
    draft = await latest_draft(session, run.project_id, run.task_key) if options.plan else None  # Resume planning
    spec = run_input(
        found,
        run.id,
        start.placed.pool,
        run_link(settings, found.ref.name, run.id),
        handoff,
        started_by=StartedBy(run.started_by),
        number=run_number(run.workflow_id),
        idle_stop=settings.interactive.idle_stop,
        proposal=draft.proposal if draft else None,
        resumed_session=await _with_files(session, run, draft.saved) if draft and draft.saved else None,
        task_branch=task_branch,
    ).model_copy(
        update={
            "opening_context": options.opening_context,
            "resume_message": _resume_message(options),
            "scores_runs": list(options.scores_runs or []),
            "starts_without_slot": start.placed.waits,
            "started_by_user": run.started_by_user,
            "factory_url": _factory_url(settings),
            **start.placed.picked,
        }
    )
    return dry_input(spec, start.bases, options.dry)


def _factory_url(settings: Settings) -> str:
    """Return the address a chat's agent calls fact at, the UI's; "" on a factory without accounts, which has no token."""
    return (settings.ui.url or settings.api_url).rstrip("/") if settings.supabase.url else ""


async def _with_files(session: AsyncSession, run: Run, saved: SavedSession) -> SavedSession:
    """Return the draft's session with the files people attached in its conversation, for the run's fresh workspace."""
    return saved.model_copy(update={"files": await attached_before(session, run.project_id, run.task_key)})


def _resume_message(options: StartOptions) -> RunInstruction | None:
    """Return the chat's message that resumes its draft, said now; None without one."""
    if not options.message and not options.files:
        return None
    return RunInstruction(
        author=options.author,
        at=utcnow(),
        text=options.message,
        answers=list(options.answers),
        files=list(options.files),
    )


async def _start_in_temporal(  # noqa: PLR0913, PLR0917 - the start's parts
    state: State, session: AsyncSession, options: StartOptions, start: RoutedStart, run: Run, spec: RunInput
) -> bool:
    """
    Store its message's files with the run, then start its workflow; False when its id is taken in Temporal.

    When Temporal does not take it for another reason (502 for a refusal), its run failed, or waits again when it waited.
    """
    found = start.found
    queue = builtin_queue(found.ref.name) if found.built_in else workflow_queue(found.ref.name)
    try:
        await store_with_run(state.artifacts, run.id, options.files)
        await start.client.start_workflow(start.workflow_type, spec, id=run.workflow_id, task_queue=queue, **start.pin)
    except WorkflowAlreadyStartedError:
        return False
    except Exception as exc:
        await (put_back(session, run, options.asked) if options.waiting else _mark_start_failed(session, run, found))
        if isinstance(exc, RPCError):
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Temporal refused the start: {exc}") from exc
        raise
    return True
