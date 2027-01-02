"""
Drop: a person closes a task they will not do, from its page or a filed idea's inbox item (`ui-tasks.md`, Drop).

`POST /projects/{project}/tasks/{key}/drop` (`{note}`, optional) reads the task afresh and refuses (409) one it is not
offered on: anything but an open `idea`, `planned` or `ready` task (`blocked` is a ready task with a hold), so never a
task with a run going (a planning run's included), one held for a person, one whose change set is open (in review), a
scheduled task (its Ready switch turns it off) or a planning session task (Discard ends it). A human task
(`type:human`) is dropped held or not: its card offers Drop beside Done. It closes an issue as not
planned through the task source, after a `fact[bot]` comment naming who dropped it (`fact.api.authors.author_of`) and
the note, its labels left as they were, then writes it through to the mirror before answering; a created internal task's
row is closed `dropped`. Either resolves the task's `task_filed`. One task at a time; nothing else changes: the tasks it
blocks and its sub-issues stay as they are.

Drop is also a chat's answer on a held task (`chat`, `docs/spec/planning-sessions.md`, An answer): its hold and the
chat's own planning run then refuse nothing, and any other run going still does. Either way it first settles the
task's open chat (`fact.api.chat_answers`), whose plan is discarded and whose run ends.
"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Annotated

from fact.api import analytics_tasks, audit
from fact.api.analytics import AnalyticsEvent
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_task
from fact.api.authors import author_of
from fact.api.chat_answers import settle_chat
from fact.api.filed_notifications import task_triaged
from fact.api.mirror import store as mirror_store
from fact.api.mirror_writes.internal import internal_source, read_internal
from fact.api.routers.project_tasks import Session, _check_key, _read, _running, _source
from fact.api.task_schemas import TaskOut
from fact.api.write_through import write_through
from fact.core.enums import OPEN_RUN_STATUSES, ChangeSetState, OutputType, RunTrigger
from fact.core.gates import NOTE_MAX_CHARS
from fact.core.logging import get_logger
from fact.core.models import Project, Run, RunOutputRow
from fact.core.tasks import (
    DROPPED,
    TaskState,
    TaskView,
    drop_comment,
    is_internal,
    is_session_task,
    results_chat_of,
)
from fact.core.tasks.github_fields import is_human_task
from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", dependencies=[USER])

NOT_PLANNED = "not_planned"  # an issue's close reason once dropped
DROPPABLE = frozenset({TaskState.idea, TaskState.planned, TaskState.ready, TaskState.blocked})
_WHY = {
    TaskState.closed: "it is closed already",
    TaskState.running: "a run of it is going: stop the run first",
    TaskState.needs_human: "it is held for a person: answer it with Done or Reschedule",
}


class DropIn(BaseModel):
    """Why the person drops the task, if they say."""

    note: str = Field(default="", max_length=NOTE_MAX_CHARS)
    chat: bool = False  # the task's chat answers it: neither its hold nor the chat's own run refuses it


async def _working(session: AsyncSession, project: str) -> set[str]:
    """Keys of the project's tasks with a run going that is not a planning run: a chat's own is no reason to refuse."""
    query = (
        select(Run.task_key)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.status.in_(OPEN_RUN_STATUSES), Run.trigger != RunTrigger.PLAN)
    )
    return set((await session.scalars(query)).all())


async def _in_review(session: AsyncSession, project: str, key: str) -> bool:
    """Whether a run of the task left its change set open: its PRs are the task's work, closed or merged on GitHub."""
    query = (
        select(RunOutputRow.id)
        .join(Run, Run.id == RunOutputRow.run_id)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, func.lower(Run.task_key) == key.lower())
        .where(RunOutputRow.output_type == OutputType.CHANGE_SET, RunOutputRow.state == ChangeSetState.OPEN)
        .limit(1)
    )
    return (await session.scalar(query)) is not None


async def _refusal(session: AsyncSession, project: str, view: TaskView, *, chat: bool = False) -> str | None:
    """Why the task may not be dropped, read afresh; None when it may (`chat`: its chat answers a hold with Drop)."""
    key = view.task.key
    held = view.state == TaskState.needs_human and (chat or is_human_task(view.labels))  # a human task: Drop or Done
    if view.state not in DROPPABLE and not held:
        return _WHY.get(view.state, f"it is {view.state}")
    if is_session_task(key):
        return "it is a planning session's task: Discard ends it"
    if results_chat_of(key) is not None:
        return "it is a chat on results: Discard ends it"
    if is_internal(key):
        row = await mirror_store.find(session, key)
        if row is None or row.cron is not None:
            return "it is a scheduled task: the Ready switch turns it off"
    if await _in_review(session, project, key):
        return "the change set is open: close or merge the PR on GitHub"
    return None


async def _refuse_unless_droppable(session: AsyncSession, project: str, view: TaskView, *, chat: bool) -> None:
    why = await _refusal(session, project, view, chat=chat)
    if why is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{view.task.key} cannot be dropped: {why}")


@router.post(
    "/projects/{project}/tasks/{key:path}/drop",
    dependencies=[
        project("write", by_task()),
        chat_act(ChatLevel.CONSEQUENCES, words.says("Drop {}", "Dropped {}", "It is closed as not planned."), own=True),
    ],
)
async def drop_task(  # noqa: PLR0913 - the route's parameters
    project: str,
    key: str,
    request: Request,
    session: Session,
    background: BackgroundTasks,
    *,
    body: Annotated[DropIn | None, Body()] = None,
) -> TaskOut:
    """
    Drop the task: close it as not planned (an issue `not_planned` with a comment, an internal task `dropped`).

    Refused (409) unless it is an open idea, planned or ready task with no run going and no change set open, and
    neither a scheduled task nor a planning session task; from its chat (`chat`), a held one too, the chat's run going.
    Its open chat is settled first. The mirror holds it closed when this answers.
    """
    _check_key(key)
    note, chat = (body.note, body.chat) if body is not None else ("", False)
    running = await (_working if chat else _running)(session, project)
    if is_internal(key):
        view = await read_internal(session, project, key, running)
        await _refuse_unless_droppable(session, project, view, chat=chat)
        await settle_chat(request, session, project, view.task.key)
        await internal_source(session).drop(view.task.key, drop_comment(await author_of(request, session), note))
        reason = DROPPED
    else:
        async with _source(request.app.state.settings, session, project) as source:
            view = await _read(source, project, key, running)
            await _refuse_unless_droppable(session, project, view, chat=chat)
            await settle_chat(request, session, project, view.task.key)
            await source.drop(view.task.key, drop_comment(await author_of(request, session), note))
        await write_through(request, session, background, view.task.key, project=project, closed=NOT_PLANNED)
        reason = NOT_PLANNED
    await task_triaged(session, view.task.key)
    log.info("task_dropped", task_key=view.task.key, noted=bool(note.strip()))
    await audit.record(session, request, "task.drop", view.task.key)
    viewer = request.state.viewer.user_id
    await analytics_tasks.task_event(session, AnalyticsEvent.TASK_DROPPED, project, view.task.key, viewer)
    await session.commit()
    closed = TaskOut.of(replace(view, state=TaskState.closed))
    return closed.model_copy(update={"close_reason": reason, "closed_at": datetime.now(UTC)})
