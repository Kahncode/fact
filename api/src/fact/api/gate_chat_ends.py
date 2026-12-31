"""
A gate's chat ends with its gate (`docs/spec/asking-a-person.md`, Talking it through; `fact.api.gate_chats`).

Once the gate's step finishes (answered from the chat, the card or anywhere else) or its run ends other than `failed`,
or the question a failed run left is answered (`fact.api.routers.failed_gates`), `close_chats` closes
the chat task `completed`, which takes it out of the Chats list. `end_chats` then settles what the chat did not commit,
as an answer on a task settles its chat (`fact.api.chat_answers`): it marks its `proposal` output `answered`, stops the
open run (`answered`; its end notifies no one, as any end of a gate's chat) and deletes its work branch, which closes
the PR a failed commit left open, unless an earlier session's `.fact/` PR is in review from it. The conversation stays.

A chat whose plan is being committed is left alone: its own commit answers the gate or stops the gated run, so it closes
the gate it then ends on. When that commit fails after all, the run waits for no one: its end settles it
(`closing_chats`, from `PATCH /runs/{run_id}`).

A failed run's question also resolves with no answer (its task released, closed or started again, where no chat can be
ended): each of the foreman's passes ends the chats still open on a gate that is not (`end_closed_gates`).
"""

from fact.api.counted_runs import last_open_or_started
from fact.api.draft_branches import delete_branches
from fact.api.gate_chats import chat_key, find_gate
from fact.api.mirror.store import find
from fact.api.planning_drafts import cancel_run, mark_proposal
from fact.api.planning_sessions import COMPLETED, close_session_task, proposal_settled
from fact.api.repository_confirmations import project_repositories
from fact.core.action_steps import ACTION_KEY, ActionProgress, ActionStepState
from fact.core.enums import OPEN_RUN_STATUSES, ChangeSetState, RunOutcome, StepExecutor, StepStatus
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow, Step
from fact.core.run_output_keys import ANSWERED, CHANGE_SET_KEY
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import gate_of_chat, internal_key, planning_branch
from fact.core.tasks.base import GATE_CHAT_TASK_PREFIX
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


async def close_chats(session: AsyncSession, run_id: str, gate_id: str | None = None) -> list[str]:
    """
    Close the open chat tasks of the run's gate `gate_id` (None: of every gate of the run); return their runs to settle.

    The caller commits, then settles those runs (`end_chats`).
    """
    run = await session.get(Run, run_id)
    project = await session.get(Project, run.project_id) if run is not None else None
    if project is None:
        return []
    start = chat_key(project.name, run_id, gate_id or "")
    query = select(MirroredTask).where(
        MirroredTask.project == project.name,
        MirroredTask.key.startswith(start, autoescape=True),
        MirroredTask.state == "open",
    )
    rows = [row for row in await session.scalars(query) if _of_gate(row.key, run_id, gate_id)]
    runs: list[str] = []
    for row in rows:
        await close_session_task(session, row, COMPLETED)
        chat = await last_open_or_started(session, row.key)
        if chat is not None and await _unsettled(session, chat):
            runs.append(chat.id)
    return runs


async def answered_gate_chats(session: AsyncSession, step: Step, was: str) -> list[str]:
    """Close the chat of a gate whose step just finished (`close_chats`); return its runs to settle."""
    gate_id = (step.outputs or {}).get("gate_id")
    if step.executor != StepExecutor.GATE or step.status != StepStatus.FINISHED or was == StepStatus.FINISHED:
        return []
    return await close_chats(session, step.run_id, gate_id) if isinstance(gate_id, str) else []


async def closing_chats(session: AsyncSession, run: Run) -> list[str]:
    """Return the chats to settle as `run` ends: those of its gates, or itself, a chat whose gate closed meanwhile."""
    if gate_of_chat(run.task_key) is None:
        if run.outcome == RunOutcome.FAILED:  # its question outlives it, and so does the chat about it
            return []
        return await close_chats(session, run.id)
    task = await find(session, run.task_key)
    over = task is not None and task.state != "open"
    return [run.id] if over and await _unsettled(session, run) else []


async def _unsettled(session: AsyncSession, chat: Run) -> bool:
    """Whether the chat's run is open, or holds a draft: it did not commit, and nothing settled it."""
    return chat.outcome != RunOutcome.SUCCEEDED and not await proposal_settled(session, chat.id)


async def end_closed_gates(state: State, project: str) -> None:
    """End each of the project's open gate chats whose gate waits no more (module docstring)."""
    async with state.sessions() as session:
        keys = await session.scalars(
            select(MirroredTask.key).where(
                MirroredTask.project == project,
                MirroredTask.key.startswith(internal_key(project, GATE_CHAT_TASK_PREFIX), autoescape=True),
                MirroredTask.state == "open",
            )
        )
        chats: list[str] = []
        for run_id, gate_id in filter(None, map(gate_of_chat, keys.all())):
            if not (await find_gate(session, run_id, gate_id)).is_open:
                chats += await close_chats(session, run_id, gate_id)
        await session.commit()
    await end_chats(state, chats)


def _of_gate(key: str, run_id: str, gate_id: str | None) -> bool:
    gate = gate_of_chat(key)
    return gate is not None and gate[0] == run_id and (gate_id is None or gate[1] == gate_id)


async def _committing(session: AsyncSession, chat: Run) -> bool:
    """Whether the open run commits its plan, or did and is about to end: its last action has no failed step."""
    if chat.status not in OPEN_RUN_STATUSES:
        return False
    query = select(RunOutputRow.data).where(RunOutputRow.run_id == chat.id, RunOutputRow.key == ACTION_KEY)
    data = await session.scalar(query)
    if data is None:
        return False
    return all(step.state != ActionStepState.FAILED for step in ActionProgress.model_validate(data).steps)


async def end_chats(state: State, run_ids: list[str]) -> None:
    """
    Settle each of the chats' runs `run_ids` (module docstring), in a session of its own (a background task's).

    Best effort: the gate's answer stands whatever happens here. A run Temporal does not stop is closed already as a
    chat, and only waits for a message no one sends.
    """
    async with state.sessions() as session:
        for run_id in run_ids:
            try:
                await _settle(state, session, run_id)
            except Exception as exc:  # noqa: BLE001 - logged, and the next chat is settled all the same
                await session.rollback()
                log.warning("gate_chat_not_settled", run_id=run_id, error=str(exc))


async def _in_review(session: AsyncSession, chat: Run) -> bool:
    """Whether the `.fact/` PR an earlier session of the chat opened, from the same work branch, is open."""
    query = (
        select(RunOutputRow.id)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(Run.project_id == chat.project_id, Run.task_key == chat.task_key)
        .where(RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.state == ChangeSetState.OPEN)
        .limit(1)
    )
    return await session.scalar(query) is not None


async def _settle(state: State, session: AsyncSession, run_id: str) -> None:
    chat = await session.get(Run, run_id)
    project = await session.get(Project, chat.project_id) if chat is not None else None
    if chat is None or project is None:
        return
    if await _committing(session, chat):
        log.info("gate_chat_committing", run_id=run_id, task_key=chat.task_key)
        return
    await mark_proposal(session, chat.id, ANSWERED)
    await session.commit()  # first: its run's own end then finds it settled (`closing_chats`)
    if chat.status in OPEN_RUN_STATUSES:  # and ended, before the branch goes, so no checkpoint pushes after it
        await cancel_run(state, session, chat, ANSWERED)
    if await _in_review(session, chat):
        log.info("gate_chat_settled", run_id=run_id, task_key=chat.task_key, deleted=[])
        return
    repos = await project_repositories(session, project)
    deleted = await delete_branches(github_app.shared_app(state.settings), repos, planning_branch(chat.task_key))
    log.info("gate_chat_settled", run_id=run_id, task_key=chat.task_key, deleted=deleted)
