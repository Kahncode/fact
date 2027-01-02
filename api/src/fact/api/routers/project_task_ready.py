"""
Mark ready and Release on a task's page: the label writes that let the scheduler start it.

Mark ready adds `fact:ready` (dropping `fact:planned` and `fact:idea`) and Release removes `fact:needs-human` (the
hold) through the task source, then each hydrates the issue into the mirror (best effort), as every write-back does. An internal task is
released on its mirror row, and Mark ready turns a scheduled task on (`fact.api.schedule_switch`).

A human task (`type:human`, `docs/spec/planning.md`, Human tasks) is never marked ready (409), and Release, its Done,
closes it as completed instead of removing the label: no run follows, so it takes no instructions (422).

Release is Done and Reschedule, on the task's card and in its chat alike: it first settles the task's open chat
(`fact.api.chat_answers`), whose plan is discarded and whose run ends.
"""

from dataclasses import replace
from typing import Annotated

from fact.api import analytics_tasks, audit, run_instructions
from fact.api.analytics import AnalyticsEvent
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_task
from fact.api.authors import author_of
from fact.api.chat_answers import settle_chat
from fact.api.mirror_writes.internal import read_internal, release_internal
from fact.api.routers.project_tasks import Session, _check_key, _read, _running, _source
from fact.api.routers.tasks import refresh_mirror
from fact.api.schedule_switch import switch_schedule
from fact.api.scheduler import start_ready
from fact.api.task_schemas import TaskOut
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.tasks import TaskSource, TaskState, TaskView, is_internal
from fact.core.tasks.github_fields import IDEA_LABEL, READY_LABEL, is_human_task, state_labels
from fact.core.tasks.views import is_running, open_state
from fastapi import APIRouter, BackgroundTasks, Body, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", dependencies=[USER])


def _marked_ready(view: TaskView, running: set[str]) -> TaskView:
    """Return the view once `fact:ready` replaced its other state labels, without reading the task's graph again."""
    add, remove = state_labels("ready")
    labels = (*(n for n in view.labels if n.lower() not in {*add, *remove}), *add)
    state = open_state(
        closed=False,
        needs_human=view.task.needs_human,
        running=is_running(view.task.key, running),
        ready=True,
        blocked_by=view.blocked_by,
        waits_on_hidden=view.waits_on_hidden,
    )
    return replace(view, labels=labels, state=state)


def _released(view: TaskView, running: set[str]) -> TaskView:
    """Return the view once `fact:needs-human` is gone, without reading the task again."""
    labels = tuple(n for n in view.labels if n.lower() != NEEDS_HUMAN)
    state = open_state(
        closed=False,
        needs_human=False,
        running=is_running(view.task.key, running),
        ready=any(n.lower() == READY_LABEL for n in labels),
        blocked_by=view.blocked_by,
        waits_on_hidden=view.waits_on_hidden,
        idea=any(n.lower() == IDEA_LABEL.lower() for n in labels),
    )
    return replace(view, task=view.task.model_copy(update={"needs_human": False}), labels=labels, state=state)


@router.post(
    "/projects/{project}/tasks/{key:path}/ready",
    dependencies=[
        project("write", by_task()),
        chat_act(
            ChatLevel.CONSEQUENCES, words.says("Mark {} ready", "Marked {} ready", "fact may then start it by itself.")
        ),
    ],
)
async def mark_ready(
    project: str, key: str, request: Request, session: Session, background: BackgroundTasks
) -> TaskOut:
    """
    Add `fact:ready` to the issue, dropping `fact:planned` and `fact:idea`; turn a scheduled task on.

    One task source reads the task and writes the labels. A human task is refused (409). A scheduled
    task drops `fact:planned` from its row, which makes nothing due: its next fire does. Another internal task is 422.
    """
    _check_key(key)
    running = await _running(session, project)
    if is_internal(key):
        row = await switch_schedule(session, project, key, on=True)
        await audit.record(session, request, "task.ready", row.key)
        await _captured(session, request, AnalyticsEvent.TASK_MARKED_READY, project, row.key)
        await session.commit()
        return TaskOut.of(await read_internal(session, project, row.key, running))
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running)
        if is_human_task(view.labels):
            raise HTTPException(status.HTTP_409_CONFLICT, human_refusal(view.task.key, "is never marked ready"))
        add, remove = state_labels("ready")
        await source.set_labels(view.task.key, add=add, remove=remove)
    await _write_through(request, session, background, view.task.key)
    await audit.record(session, request, "task.ready", view.task.key)
    await _captured(session, request, AnalyticsEvent.TASK_MARKED_READY, project, view.task.key)
    await session.commit()
    return TaskOut.of(_marked_ready(view, running))


class ReleaseIn(BaseModel):
    """What a person says on Done or Reschedule: instructions for the task's next run, if any."""

    instructions: str = Field(default="", max_length=run_instructions.INSTRUCTIONS_MAX_CHARS)


@router.post(
    "/projects/{project}/tasks/{key:path}/release",
    dependencies=[
        project("write", by_task()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Release {} from the hold", "Released {} from the hold", "fact may then start it by itself."),
            own=True,
        ),
    ],
)
async def release_task(  # noqa: PLR0913 - the route's parameters
    project: str,
    key: str,
    request: Request,
    session: Session,
    background: BackgroundTasks,
    *,
    body: Annotated[ReleaseIn | None, Body()] = None,
) -> TaskOut:
    """
    Release the issue's hold: remove `fact:needs-human` through the task source, so the scheduler may start it again.

    The mirror's write-through resolves the task's `task_held` notifications and fills its pool. The task's open chat
    is settled first (`fact.api.chat_answers.settle_chat`), but a release that is refused leaves it open. Releasing a
    task that is not held changes nothing more. A human task is closed as completed instead (`_done_human`). Non-empty
    `instructions` are stored for the task's next run in the same transaction, the signed-in person their author
    (`fact.api.run_instructions`). The body may be empty.
    """
    _check_key(key)
    instructions = body.instructions if body is not None else ""
    running = await _running(session, project)
    if is_internal(key):  # its row is its truth: written there, no hydrate
        await settle_chat(request, session, project, key)
        await run_instructions.add(session, project, key, await author_of(request, session), instructions)
        await release_internal(session, project, key)  # commits them with the release
        await audit.record(session, request, "task.release", key)
        await _captured(session, request, AnalyticsEvent.TASK_RELEASED, project, key)
        await session.commit()
        background.add_task(start_ready, request.app.state, project)
        return TaskOut.of(await read_internal(session, project, key, await _running(session, project)))
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running)
        if is_human_task(view.labels):
            return await _done_human(
                request, session, background, source, view, project=project, instructions=instructions
            )
        await settle_chat(request, session, project, view.task.key)  # once nothing refuses the release
        running = await _running(session, project)  # without the chat's run, which just ended
        await source.set_labels(view.task.key, add=[], remove=[NEEDS_HUMAN])
    await _write_through(request, session, background, view.task.key)
    log.info("task_released", task_key=view.task.key)
    await run_instructions.add(session, project, view.task.key, await author_of(request, session), instructions)
    await audit.record(session, request, "task.release", view.task.key)
    await _captured(session, request, AnalyticsEvent.TASK_RELEASED, project, view.task.key)
    await session.commit()
    return TaskOut.of(_released(view, running))


def human_refusal(key: str, what: str) -> str:
    """Say why a human task refuses an action meant for one fact runs."""
    return f"{key} {what}: it is a task for a person (type:human), fact never runs it"


async def _done_human(  # noqa: PLR0913 - the release's facts
    request: Request,
    session: AsyncSession,
    background: BackgroundTasks,
    source: TaskSource,
    view: TaskView,
    *,
    project: str,
    instructions: str,
) -> TaskOut:
    """
    Done on a human task: close it as completed through the task source, so what it blocks may start.

    Instructions are refused (422): no run follows. The write-through resolves its `task_held` and fills the pool.
    """
    key = view.task.key
    if instructions.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, human_refusal(key, "takes no instructions"))
    await settle_chat(request, session, project, key)
    await source.close(key)
    await _write_through(request, session, background, key)
    log.info("human_task_done", task_key=key)
    await audit.record(session, request, "task.release", key)
    await _captured(session, request, AnalyticsEvent.TASK_RELEASED, project, key)
    await session.commit()
    return TaskOut.of(replace(view, state=TaskState.closed)).model_copy(update={"close_reason": "completed"})


async def _captured(
    session: AsyncSession, request: Request, analytics_event: AnalyticsEvent, project: str, key: str
) -> None:
    """Capture the task's product event, the signed-in person its person (`fact.api.analytics_tasks`)."""
    await analytics_tasks.task_event(session, analytics_event, project, key, request.state.viewer.user_id)


async def _open_issue(source: TaskSource, project: str, key: str, running: set[str]) -> TaskView:
    """Read the task a label write goes to: an open issue (an internal task is 422; closed, 409)."""
    if is_internal(key):
        detail = f"{key} is an internal task: the schedule makes it ready, and only fact writes the labels"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    view = await _read(source, project, key, running)
    if view.state == TaskState.closed:
        detail = f"{view.task.key} is closed: reopen it in the tracker first"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return view


async def _write_through(request: Request, session: AsyncSession, background: BackgroundTasks, key: str) -> bool:
    """Hydrate the issue just written into the mirror (best effort: the next sync pass mirrors it); say if it was."""
    try:
        await refresh_mirror(request, session, background, key)
    except (HTTPException, IntegrityError) as exc:
        log.warning("task_write_mirror_failed", task_key=key, error=str(exc))
        return False
    return True
