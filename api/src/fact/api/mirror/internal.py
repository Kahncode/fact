"""
Internal tasks on the task mirror (`fact.core.tasks.internal`): their source is their rows.

An internal task's row is its truth, so its source reads and writes the database.

`MirrorInternalTasks` is the `InternalTasks` of the API: a row's task and labels, its label writes and its closing (a
created task's; a scheduled task's row, with a cron, stays open); `read_internal`
and `release_internal` are the Tasks page's read and Release of one. A write that
releases the hold (`fact:needs-human` removed) resolves the task's `task_held`, as saving an issue does; one that adds
it sends nothing here, as the run end or the failure cap that holds it records its own `task_held`.
"""

from collections.abc import Collection
from datetime import UTC, datetime

from fact.api.held_notifications import is_held
from fact.api.mirror.compute import is_ready
from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find
from fact.api.notification_resolve import task_released
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import InternalTask, InternalTaskSource, TaskView, is_internal, parse_key
from fact.core.tasks.github_fields import acceptance_criteria
from fact.core.types import Task
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


def task_of(row: MirroredTask) -> Task:
    """
    Return the task an internal row describes, its acceptance criteria parsed from its body as an issue's are.

    A body from a prompt file (a scheduled task's) is read when a run starts, not here.
    """
    labels = row.labels or []
    return Task.model_validate(
        {
            "key": row.key,
            "id": parse_key(row.key).id,
            "title": row.title,
            "body": row.body or "",
            "acceptance_criteria": acceptance_criteria(row.body or ""),
            "type": row.work_type or "chore",
            "complexity": row.complexity or "standard",
            "priority": row.priority,
            "labels": list(labels),
            "needs_human": any(n.lower() == NEEDS_HUMAN for n in labels),
        }
    )


def merged_labels(labels: list[str], add: list[str], remove: list[str]) -> list[str]:
    """`labels` without `remove` and with `add`, compared case-insensitively, in their order."""
    gone = {n.lower() for n in remove}
    kept = [n for n in labels if n.lower() not in gone]
    have = {n.lower() for n in kept}
    return kept + [n for n in dict.fromkeys(add) if n.lower() not in have]


class MirrorInternalTasks:
    """The internal tasks of the mirror, in `session`; the caller commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _row(self, key: str) -> MirroredTask | None:
        row = await find(self._session, key) if is_internal(key) else None
        return row if row is not None and not row.minimal else None

    async def read(self, key: str) -> InternalTask | None:
        row = await self._row(key)
        if row is None:
            return None
        closed = row.state == "closed"
        return InternalTask(task=task_of(row), labels=tuple(row.labels or []), ready=is_ready(row), closed=closed)

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        row = await self._row(key)
        if row is None:
            log.info("internal_task_labels_skipped", task_key=key, reason="no row")
            return
        was_held = is_held(row)
        row.labels = merged_labels(list(row.labels or []), add, remove)
        if was_held and not is_held(row):
            await task_released(self._session, row.key)
        await self._session.flush()

    async def close(self, key: str, reason: str) -> None:
        row = await self._row(key)
        if row is None or row.cron is not None:  # a scheduled task is never closed: free for its next fire
            log.info("internal_task_close_skipped", task_key=key, reason="no row" if row is None else "scheduled")
            return
        row.state, row.close_reason, row.closed_at = "closed", reason, datetime.now(UTC)
        await refresh(self._session, [row.key])


def internal_source(session: AsyncSession) -> InternalTaskSource:
    """Return the internal task source over the mirror in `session`; the caller commits its writes."""
    return InternalTaskSource(MirrorInternalTasks(session))


async def read_internal(session: AsyncSession, project: str, key: str, running: Collection[str]) -> TaskView:
    """Read internal task `key` of `project` as the Tasks page shows it; 404 when it has no row."""
    view = None
    if (parse_key(key).project or "").lower() == project.lower():
        view = await internal_source(session).view(key, running)
    if view is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Task {key} not found in project {project}")
    return view


async def release_internal(session: AsyncSession, project: str, key: str) -> None:
    """Release the task's hold: remove `fact:needs-human` from its row (resolving its `task_held`), then commit."""
    view = await read_internal(session, project, key, ())
    await internal_source(session).set_labels(view.task.key, add=[], remove=[NEEDS_HUMAN])
    await session.commit()
