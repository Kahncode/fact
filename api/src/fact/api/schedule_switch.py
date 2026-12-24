"""
A person's switch of a scheduled task, off and on, with no commit (`docs/spec/scheduled-tasks.md`, Scheduled tasks).

A scheduled task is off while its mirror row carries `fact:planned`, on otherwise: the label is written through the
internal task source on its row, its truth, and the schedule sync leaves it alone. An off task ignores its fires
(`POST /tasks/{key}/fire`), and turning it off drops a fire no run consumed (`due_since`), so turning it on again starts
nothing at once. Turning it on records when (`switched_on_at`), so a resume of a paused project does not count the fires
before it as missed (`fact.api.missed_fires`). `enabled: false` in the schedule's file stays the off switch in code, and removes the task.
"""

from datetime import UTC, datetime

from fact.api.mirror.compute import has_label
from fact.api.mirror.internal import internal_source
from fact.api.mirror.store import find
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_internal
from fact.core.tasks.github_fields import PLANNED_LABEL
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession


def is_off(row: MirroredTask) -> bool:
    """Tell whether the scheduled task's row is switched off: it carries `fact:planned`."""
    return row.cron is not None and has_label(row, PLANNED_LABEL)


async def switch_schedule(session: AsyncSession, project: str, key: str, *, on: bool) -> MirroredTask:
    """
    Turn scheduled task `key` of `project` on or off on its row and return the row; the caller commits.

    404 when the project has no such internal task; 422 for an internal task without a schedule.
    """
    row = await find(session, key) if is_internal(key) else None
    if row is None or row.minimal or (row.project or "").lower() != project.lower():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Task {key} not found in project {project}")
    if row.cron is None:
        detail = f"{row.key} has no schedule: only a scheduled task is turned off and on"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    if on:
        if is_off(row):  # on already: it ignored no fire
            row.switched_on_at = datetime.now(UTC)
        await internal_source(session).set_labels(row.key, add=[], remove=[PLANNED_LABEL])
    else:
        await internal_source(session).set_labels(row.key, add=[PLANNED_LABEL], remove=[])
        row.due_since = None  # a pending fire goes: turning it on again starts nothing at once
    await session.flush()
    return row
