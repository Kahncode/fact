"""
A scheduled start whose `route` hook gave no workflow holds its task.

See `docs/spec/workflow-routing.md`, When routing fails.

`hold_routing_failed` makes no run: it adds `fact:needs-human` (keeping `fact:ready`) and comments the error through
the task's source (`fact.core.tasks.events.hold`), writes the label through to the mirror and adds one run-less
`task_held` titled `<title> is held: routing failed`, its body the error. It does so once per error message: the
mirror row keeps the error (`route_held_for`) and the build id of the version that answered (`route_held_build`), so
a second pass with the same error holds nothing again. Best effort: a failure is logged, and the start is refused anyway.

`release_routing_holds` runs once a new config version of the project is current (the project's runner says so,
`POST /api/v1/runner/projects/{project}/route-holds/release`): each routing hold of another version is released, its label
removed and its `task_held` resolved, and the scheduler routes the task again on the new version. A hold a person
already released (the label removed, its `task_held` resolved) only forgets its error.
"""

from datetime import UTC, datetime

import httpx
from fact.api.mirror import store as mirror_store
from fact.api.notification_resolve import task_released
from fact.api.routing import RoutingError
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.core.config_files import ConfigError
from fact.core.db import roll_back
from fact.core.enums import DEFAULT_SEVERITY, NotificationType
from fact.core.github import GitHubError
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.models import Notification, Project
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.events import hold
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

ROUTE_HELD = "route_held:"  # the dedupe key prefix of a routing hold's `task_held`: `route_held:<key>:<time>`
HELD_REASON = "routing failed"
HOLD_ERRORS = (ConfigError, TaskReadError, GitHubError, httpx.HTTPError, IntegrityError)


def held_title(title: str) -> str:
    return f"{title} is held: {HELD_REASON}"


def held_text(task_key: str, error: str) -> str:
    """Say why the task is held and what releases it: the comment."""
    text = (
        f"**Needs you.** fact could not choose this task's workflow: routing failed: {error}. Fix the project's "
        "`.fact/hooks/route.py`: once the fixed version is current, fact releases this task itself."
    )
    if task_key.startswith("fact:"):  # an internal task's label is on its row, which no person edits
        return text
    return f"{text} Removing the `{NEEDS_HUMAN}` label routes it again at once."


def _prefix(task_key: str) -> str:
    return f"{ROUTE_HELD}{task_key.lower()}:"


async def hold_routing_failed(
    settings: Settings, session: AsyncSession, ref: ProjectRef, task_key: str, error: RoutingError
) -> bool:
    """Hold the task for its routing error, once per error message; whether it held it now. Best effort."""
    row = await mirror_store.find(session, task_key)
    if row is None or row.route_held_for == error.message:
        return False
    try:
        await _hold(settings, session, ref, row, error)
    except HOLD_ERRORS as exc:
        await session.rollback()
        log.warning("route_hold_failed", task_key=task_key, error=str(exc))
        return False
    log.info("task_held_routing", task_key=task_key, project=ref.name, error=error.message)
    return True


async def _hold(
    settings: Settings, session: AsyncSession, ref: ProjectRef, row: MirroredTask, error: RoutingError
) -> None:
    async with key_source(settings, session, ref, row.key) as source:
        if source is not None:
            await hold(source, row.key, held_text(row.key, error.message))
    if NEEDS_HUMAN.lower() not in (n.lower() for n in row.labels):
        row.labels = [*row.labels, NEEDS_HUMAN]  # written through: the mirror holds it at once
    row.route_held_for, row.route_held_build = error.message, error.build_id
    now = datetime.now(UTC)
    session.add(
        Notification(
            run_id=None,
            project_id=await session.scalar(select(Project.id).where(Project.name == ref.name)),
            task_key=row.key,
            notification_type=NotificationType.TASK_HELD,
            severity=DEFAULT_SEVERITY[NotificationType.TASK_HELD],
            title=held_title(row.title or row.key)[:300],
            body=error.message,
            held_reason=HELD_REASON,
            dedupe_key=f"{_prefix(row.key)}{now.strftime('%Y%m%dT%H%M%S%f')}"[:300],
        )
    )
    await session.commit()


async def _still_held(session: AsyncSession, task_key: str) -> bool:
    """Whether the task's routing hold is still open: its `task_held` unresolved."""
    query = select(Notification.id).where(
        Notification.notification_type == NotificationType.TASK_HELD,
        Notification.resolved_at.is_(None),
        func.lower(Notification.dedupe_key).startswith(_prefix(task_key), autoescape=True),
    )
    return await session.scalar(query.limit(1)) is not None


async def release_routing_holds(settings: Settings, session: AsyncSession, ref: ProjectRef, build_id: str) -> list[str]:
    """Release the project's routing holds another version than `build_id` answered; the keys released."""
    rows = await session.scalars(
        select(MirroredTask).where(MirroredTask.project == ref.name, MirroredTask.route_held_for.is_not(None))
    )
    # a hold of the version that failed, still the current one, stays
    held = [row for row in rows if row.route_held_build is None or row.route_held_build != build_id]
    released: list[str] = []
    for done, row in enumerate(held):
        try:
            if await _still_held(session, row.key):
                await _release(settings, session, ref, row)
                released.append(row.key)
            row.route_held_for, row.route_held_build = None, None
            await session.commit()
        except HOLD_ERRORS as exc:
            await roll_back(session, *held[done:])  # this one, logged, and those still to release
            log.warning("route_release_failed", task_key=row.key, error=str(exc))
    if released:
        log.info("route_holds_released", project=ref.name, build_id=build_id, tasks=released)
    return released


async def _release(settings: Settings, session: AsyncSession, ref: ProjectRef, row: MirroredTask) -> None:
    async with key_source(settings, session, ref, row.key) as source:
        if source is not None:
            await source.set_labels(row.key, add=[], remove=[NEEDS_HUMAN])
    row.labels = [n for n in row.labels if n.lower() != NEEDS_HUMAN.lower()]
    await task_released(session, row.key)  # its `task_held`, and any other the label held
