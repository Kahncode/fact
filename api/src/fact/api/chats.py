"""
Chats (`docs/spec/ui-chats.md`, Chats): every interactive session not settled yet, newest message first.

A chat is a task whose last run (open, or one that started: a start that never reached Temporal is skipped) is a
session run (trigger `plan`: a planning session, an AI edit or a gate's chat, each a run of its own project). It is
settled, and left out, once that run succeeded (a plan committed,
a gate answered), its draft was discarded or an answer on its task settled it (its `proposal` output `discarded` or
`answered`, `fact.api.chat_answers`); a later run of another sort settles
it too. An AI edit whose run succeeded opened its PR: it stays, `in_review`, while its task is open, until the PR
merges or closes and the task sync closes it. A chat whose task is closed is settled once its run ended, however it ended: nothing can resume it (an
AI edit stopped after its PR merged, an abandoned setup). A gate's chat is settled as soon as its task closed: its gate
was answered, or its run ended (`fact.api.gate_chats`).

Its state (`ChatState`) comes from that run and the task's conversation: `draft` once the run ended; while it is open,
`answering` until the agent spoke last in it (no message of this run yet, or the person's), then `your_turn`, or
`ready_to_commit` when the session may commit (the plan is complete; an AI edit's is `ready_for_pr`, its check passed),
which only the workflow knows: its status query is asked for those chats alone, at once, and a query that fails reads
`your_turn`. A commit that failed reads `your_turn` until the agent says the plan is complete again (`commit_error`,
cleared by the next action).

Unread is per person (`fact.core.conversation_models.ChatRead`): a chat whose last message is not a person's and is
newer than the reader's last opening of it (`mark_read`). A reader who is no person (an anonymous visitor of a public
project, the service) has read nothing and has nothing unread: every chat reads `unread` false.

`count_your_turn` counts the list's `your_turn` chats, for the badges of the Chats tabs, without loading the list: the
open runs, who spoke last in each and, as the list does, whether its session may commit.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any, Literal

from fact.api.run_start import ACTIVE_STATUSES
from fact.api.temporal import run_client
from fact.core.conversation import AuthorType
from fact.core.conversation_models import ChatRead, TaskMessage
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.gates import STATUS, WorkflowStatus
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import MirroredTask, Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.tasks import EDIT_TASK_PREFIX, is_edit_task, is_gate_chat_task
from fact.core.tasks.base import INTERNAL_PREFIX
from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer
from temporalio.client import WorkflowHandle

log = get_logger(__name__)

ChatState = Literal["answering", "your_turn", "ready_to_commit", "ready_for_pr", "in_review", "draft"]
ChatWorkflow = Literal["plan", "edit", "gate"]
LINE_CHARS = 300  # of the last message a row shows: its first lines
STATUS_TIMEOUT = 3.0  # seconds a chat's status query may take before it reads `your_turn`


class ChatOut(BaseModel):
    """One chat of the list: its task, project, workflow, state and last message, and whether the reader read it."""

    key: str  # its task: a session task, an issue being planned, an AI edit's `fact:<project>/edit-<n>`
    title: str
    project: str  # the project it is about: its task's
    workflow: ChatWorkflow  # `plan`, `edit` (an AI edit) or `gate` (a gate's chat)
    state: ChatState
    run_id: str  # its last run: the open one, or the draft's
    last_message: str  # the last message's first characters (the task's body before any)
    last_author_type: AuthorType
    last_at: datetime  # when it was said
    unread: bool  # the reader has not opened it since its last message


class ChatCount(BaseModel):
    """How many chats of the list are the person's turn (`your_turn`): the count of the Chats tabs."""

    your_turn: int


async def _last_runs(session: AsyncSession, projects: frozenset[int] | None, *, only_open: bool = False) -> list[Run]:
    """
    Return each chat's last run, among the tasks of `projects` (None: every project) that had a session run.

    `only_open`: of those, the runs still open, the only ones whose chat can wait on a person.
    """
    task = func.lower(Run.task_key)
    counted = or_(Run.status.in_(ACTIVE_STATUSES), Run.started_at.is_not(None))
    scope = [Run.project_id.in_(projects)] if projects is not None else []
    planned = select(task).where(Run.trigger == RunTrigger.PLAN, *scope)
    rank = func.row_number().over(partition_by=(Run.project_id, task), order_by=(Run.created_at.desc(), Run.id.desc()))
    latest = select(Run.id.label("id"), rank.label("rank")).where(counted, task.in_(planned), *scope).subquery()
    discarded = exists().where(
        RunOutputRow.run_id == Run.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    edits = Run.task_key.like(f"{INTERNAL_PREFIX}%/{EDIT_TASK_PREFIX}%")  # an AI edit's
    unsettled = or_(Run.status.in_(ACTIVE_STATUSES), Run.outcome.is_(None), Run.outcome != RunOutcome.SUCCEEDED, edits)
    query = (
        select(Run)
        .join(latest, and_(latest.c.id == Run.id, latest.c.rank == 1))
        .where(Run.trigger == RunTrigger.PLAN, unsettled, ~discarded)
    )
    if only_open:
        query = query.where(Run.status.in_(ACTIVE_STATUSES))
    return list(await session.scalars(query))


async def _last_messages(session: AsyncSession, runs: list[Run]) -> dict[tuple[int, str], TaskMessage]:
    """Return each chat's last message, by its run's project and task (lower case)."""
    if not runs:
        return {}
    keys = {run.task_key.lower() for run in runs}
    task = func.lower(TaskMessage.task_key)
    rank = func.row_number().over(
        partition_by=(TaskMessage.project_id, task), order_by=(TaskMessage.at.desc(), TaskMessage.id.desc())
    )
    ranked = select(TaskMessage.id.label("id"), rank.label("rank")).where(task.in_(keys)).subquery()
    query = select(TaskMessage).join(ranked, and_(ranked.c.id == TaskMessage.id, ranked.c.rank == 1))
    return {(row.project_id, row.task_key.lower()): row for row in await session.scalars(query)}


async def _tasks(session: AsyncSession, runs: list[Run]) -> dict[str, MirroredTask]:
    keys = {run.task_key.lower() for run in runs}
    if not keys:
        return {}
    query = select(MirroredTask).where(func.lower(MirroredTask.key).in_(keys))
    rows = await session.scalars(query.options(undefer(MirroredTask.body)))
    return {row.key.lower(): row for row in rows}


async def _reads(session: AsyncSession, user_id: int | None, runs: list[Run]) -> dict[str, datetime]:
    if user_id is None or not runs:
        return {}
    keys = [run.task_key for run in runs]
    rows = await session.execute(
        select(ChatRead.task_key, ChatRead.read_at).where(ChatRead.user_id == user_id, ChatRead.task_key.in_(keys))
    )
    return {key.lower(): _utc(at) for key, at in rows}


async def _ready(request: Request, session: AsyncSession, runs: list[Run]) -> set[str]:
    """Return the runs among `runs` whose session may commit now, from their workflows' status queries."""
    handles = []
    for run in runs:
        try:
            client = await run_client(request.app.state.temporal, session, run)
        except Exception as exc:  # noqa: BLE001 - Temporal out of reach: the chat reads `your_turn`
            log.debug("chat_status_unreachable", run_id=run.id, error=str(exc))
            continue
        handles.append((run.id, client.get_workflow_handle(run.workflow_id)))

    async def ready(run_id: str, handle: WorkflowHandle[Any, Any]) -> str | None:
        try:
            status = await asyncio.wait_for(
                handle.query(STATUS, result_type=WorkflowStatus),
                STATUS_TIMEOUT,
            )
        except Exception as exc:  # noqa: BLE001 - a status that cannot be read: the chat reads `your_turn`
            log.debug("chat_status_failed", run_id=run_id, error=str(exc))
            return None
        live = status.session
        return run_id if live is not None and live.can_commit and live.commit_error is None else None

    found = await asyncio.gather(*(ready(run_id, handle) for run_id, handle in handles))
    return {run_id for run_id in found if run_id is not None}


def _utc(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)  # SQLite drops the zone; fact writes UTC only


def _agent_spoke(run: Run, last: TaskMessage | None) -> bool:
    """Whether the agent (or fact) spoke last in the open run: the person's turn."""
    return last is not None and last.run_id == run.id and last.author_type != AuthorType.PERSON


def _workflow(key: str) -> ChatWorkflow:
    if is_edit_task(key):
        return "edit"
    return "gate" if is_gate_chat_task(key) else "plan"


def _in_review(run: Run) -> bool:
    """Whether the run is an AI edit's that opened its PR."""
    return is_edit_task(run.task_key) and run.status == RunStatus.FINISHED and run.outcome == RunOutcome.SUCCEEDED


def _task_closed(run: Run, tasks: dict[str, MirroredTask]) -> bool:
    """Whether the chat is settled by its task: closed (a gate's chat, an edit in review: open, else once its run ended)."""
    task = tasks.get(run.task_key.lower())
    if is_gate_chat_task(run.task_key) or _in_review(run):
        return task is None or task.state != "open"
    return run.status == RunStatus.FINISHED and task is not None and task.state != "open"


def _state(run: Run, last: TaskMessage | None, ready: set[str]) -> ChatState:
    if _in_review(run):
        return "in_review"
    if run.status == RunStatus.FINISHED:
        return "draft"
    if not _agent_spoke(run, last):
        return "answering"
    if run.id in ready:
        return "ready_for_pr" if is_edit_task(run.task_key) else "ready_to_commit"
    return "your_turn"


async def list_chats(request: Request, session: AsyncSession, projects: frozenset[int] | None) -> list[ChatOut]:
    """Return the unsettled chats of `projects` (None: every project), newest message first, read as the viewer."""
    runs = await _last_runs(session, projects)
    tasks = await _tasks(session, runs)
    runs = [run for run in runs if not _task_closed(run, tasks)]
    messages = await _last_messages(session, runs)
    reader = request.state.viewer.user_id
    reads = await _reads(session, reader, runs)
    names = dict((await session.execute(select(Project.id, Project.name))).all())
    waiting = [
        run
        for run in runs
        if run.status != RunStatus.FINISHED and _agent_spoke(run, messages.get((run.project_id, run.task_key.lower())))
    ]
    ready = await _ready(request, session, waiting)
    chats = []
    for run in runs:
        key = run.task_key.lower()
        last, task = messages.get((run.project_id, key)), tasks.get(key)
        state = _state(run, last, ready)
        at = _utc(last.at) if last is not None else _utc(run.created_at)
        author = AuthorType(last.author_type) if last is not None else AuthorType.PERSON
        read = reads.get(key)
        chats.append(
            ChatOut(
                key=run.task_key,
                title=task.title if task is not None and task.title else run.task_key,
                project=names.get(run.project_id, ""),
                workflow=_workflow(run.task_key),
                state=state,
                run_id=run.id,
                last_message=(last.body if last is not None else (task.body if task is not None else "") or "")[
                    :LINE_CHARS
                ],
                last_author_type=author,
                last_at=at,
                unread=reader is not None and author != AuthorType.PERSON and (read is None or read < at),
            )
        )
    return sorted(chats, key=lambda chat: chat.last_at, reverse=True)


async def _agent_spoke_last(session: AsyncSession, runs: list[Run]) -> list[Run]:
    """Return the open `runs` whose task's last message is the agent's, said in that run (`_agent_spoke`), no body read."""
    if not runs:
        return []
    task = func.lower(TaskMessage.task_key)
    rank = func.row_number().over(
        partition_by=(TaskMessage.project_id, task), order_by=(TaskMessage.at.desc(), TaskMessage.id.desc())
    )
    ranked = (
        select(TaskMessage.run_id, TaskMessage.author_type, rank.label("rank"))
        .where(task.in_({run.task_key.lower() for run in runs}))
        .where(TaskMessage.project_id.in_({run.project_id for run in runs}))
        .subquery()
    )
    query = select(ranked.c.run_id).where(ranked.c.rank == 1, ranked.c.author_type != AuthorType.PERSON)
    spoke = set(await session.scalars(query))
    return [run for run in runs if run.id in spoke]


async def _open_gate_chats(session: AsyncSession, runs: list[Run]) -> list[Run]:
    """Return `runs` less the gates' chats whose task closed (`_task_closed`: an open run settles no other chat)."""
    keys = {run.task_key.lower() for run in runs if is_gate_chat_task(run.task_key)}
    if not keys:
        return runs
    query = select(func.lower(MirroredTask.key)).where(
        func.lower(MirroredTask.key).in_(keys), MirroredTask.state == "open"
    )
    settled = keys - set(await session.scalars(query))
    return [run for run in runs if run.task_key.lower() not in settled]


async def count_your_turn(request: Request, session: AsyncSession, projects: frozenset[int] | None) -> ChatCount:
    """Count the chats `list_chats` gives as `your_turn`, reading only what tells them."""
    runs = await _open_gate_chats(session, await _last_runs(session, projects, only_open=True))
    waiting = await _agent_spoke_last(session, runs)
    return ChatCount(your_turn=len(waiting) - len(await _ready(request, session, waiting)))


async def mark_read(session: AsyncSession, user_id: int, task_key: str) -> None:
    """Mark the chat of `task_key` read by the person `user_id` now; the caller commits."""
    row = await session.get(ChatRead, (user_id, task_key))
    if row is None:
        session.add(ChatRead(user_id=user_id, task_key=task_key, read_at=utcnow()))
    else:
        row.read_at = utcnow()
