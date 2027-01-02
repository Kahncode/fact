"""
Editing fact's labels on a task from its page: ready or planned, priority, work type and complexity.

`docs/spec/ui-tasks.md`, Tasks; the labels are in `docs/spec/task-tracker.md`, Labels. `PATCH
/projects/{project}/tasks/{key}/labels` sets each field it is given and leaves the others: `ready` leaves `fact:ready`
or `fact:planned` alone of fact's state labels (an idea is one no more); `priority`, `type` and `complexity` replace
every label of their prefix with the one chosen (`type:epic` and `type:human` are not work types and stay). A human task is never set ready (409). One task source reads the issue and writes the labels in one call, then the
issue is hydrated into the mirror, whose change fills the project's pool, as Mark ready does; when that read fails the
row takes the labels written (`fact.api.mirror_writes.label_write`), so the page never shows the old ones again. An internal
task keeps these fields in its schedule's file (422); a closed issue is 409.

`POST /projects/{project}/tasks/{key}/planned` (Mark planned) turns a scheduled task off: `fact:planned` on its row,
its pending fire dropped (`fact.api.schedule_switch`); Mark ready turns it on again. Mark planned is for a scheduled
task only (an issue, or another internal task, is 422).
"""

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_task
from fact.api.mirror_writes.label_write import write_labels
from fact.api.routers.project_task_ready import _open_issue, _write_through, human_refusal
from fact.api.routers.project_tasks import Session, _check_key, _running, _source, _view
from fact.api.schedule_switch import switch_schedule
from fact.api.scheduler import start_ready
from fact.api.task_schemas import TaskOut
from fact.core.logging import get_logger
from fact.core.tasks import is_internal
from fact.core.tasks.github_fields import is_human_task, state_labels
from fact.core.types import EPIC_TYPE, HUMAN_TYPE, Complexity, Priority, TaskType
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from pydantic import BaseModel

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", dependencies=[USER])

KEPT_TYPES = {f"type:{EPIC_TYPE}", f"type:{HUMAN_TYPE}"}  # not work types: the Type field leaves them


class TaskLabelsIn(BaseModel):
    """The fields to set; one left out (or null) keeps its labels."""

    ready: bool | None = None
    priority: Priority | None = None
    type: TaskType | None = None
    complexity: Complexity | None = None


def _replace(labels: tuple[str, ...], prefix: str, value: str | None) -> tuple[list[str], list[str]]:
    """Return what to add and remove so `prefix:value` is the only label of its prefix (`KEPT_TYPES` aside)."""
    if value is None:
        return [], []
    wanted = f"{prefix}:{value}"
    same = [n for n in labels if n.lower().startswith(f"{prefix}:") and n.lower() not in KEPT_TYPES]
    remove = [n for n in same if n.lower() != wanted]
    add = [] if any(n.lower() == wanted for n in same) else [wanted]
    return add, remove


def label_changes(labels: tuple[str, ...], change: TaskLabelsIn) -> tuple[list[str], list[str]]:
    """Return the labels to add and to remove for `change`, from the issue's `labels`; both empty when it holds them."""
    have = {n.lower() for n in labels}
    add: list[str] = []
    remove: list[str] = []
    if change.ready is not None:
        on, off = state_labels("ready" if change.ready else "planned")
        add += [n for n in on if n not in have]
        remove += [n for n in labels if n.lower() in off]
    for prefix, value in (("priority", change.priority), ("type", change.type), ("complexity", change.complexity)):
        more, fewer = _replace(labels, prefix, value)
        add += more
        remove += fewer
    return add, remove


@router.patch(
    "/projects/{project}/tasks/{key:path}/labels",
    dependencies=[project("write", by_task()), chat_act(ChatLevel.EASY, words.change_labels)],
)
async def set_task_labels(  # noqa: PLR0913 - a route's path, body and dependencies
    project: str, key: str, body: TaskLabelsIn, *, request: Request, session: Session, background: BackgroundTasks
) -> TaskOut:
    """Set the issue's ready, priority, type and complexity labels and return the task as the mirror then holds it."""
    _check_key(key)
    running = await _running(session, project)
    async with _source(request.app.state.settings, session, project) as source:
        view = await _open_issue(source, project, key, running)
        if body.ready and is_human_task(view.labels):
            raise HTTPException(status.HTTP_409_CONFLICT, human_refusal(view.task.key, "is never marked ready"))
        add, remove = label_changes(view.labels, body)
        if add or remove:
            await source.set_labels(view.task.key, add=add, remove=remove)
    if add or remove:
        if not await _write_through(request, session, background, view.task.key):
            await write_labels(session, view.task.key, add, remove)
            background.add_task(start_ready, request.app.state, project)
        log.info("task_labels_set", task_key=view.task.key, add=add, remove=remove)
        await audit.record(session, request, "task.labels", view.task.key, detail={"add": add, "remove": remove})
        await session.commit()
    return TaskOut.of(await _view(request, session, project, view.task.key))


@router.post(
    "/projects/{project}/tasks/{key:path}/planned",
    dependencies=[
        project("write", by_task()),
        chat_act(
            ChatLevel.EASY,
            words.says(
                "Mark {} planned",
                "Marked {} planned",
                f"It ignores the schedule until it is ready again. {words.AGAIN}",
            ),
        ),
    ],
)
async def mark_planned(project: str, key: str, request: Request, session: Session) -> TaskOut:
    """Turn the scheduled task off: `fact:planned` on its row, so it ignores its fires; 422 for any other task."""
    _check_key(key)
    if not is_internal(key):
        detail = f"{key} is an issue: Mark planned turns a scheduled task off, and an issue is planned in its tracker"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    row = await switch_schedule(session, project, key, on=False)
    await audit.record(session, request, "task.planned", row.key)
    await session.commit()
    return TaskOut.of(await _view(request, session, project, row.key))
