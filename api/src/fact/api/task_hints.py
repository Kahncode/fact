"""
The change hint of a task: its row in the task mirror changed in what a page shows of it (`fact.api.events`).

The task sync and the webhook read rows again and again, and most reads find nothing new: they write only when the row
was read, which no page shows. So a hint is sent for a change of one of `SHOWN` alone, and for a row added or removed.
"""

from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import inspect
from sqlalchemy.orm import Session

PENDING_TASKS = "fact.events.pending_tasks"  # `Session.info` key: a task's key -> its project's name, sent at commit
# what a task list or a task's page shows, or orders by. `closed_at` is left out: it changes with `state`, and SQLite
# gives it back without its zone, so writing the same one would read as a change
SHOWN = (
    "project",
    "title",
    "state",
    "close_reason",
    "labels",
    "priority",
    "work_type",
    "parent",
    "sub_issues",
    "blockers",
    "depends_on",
    "effective_priority",
    "waiting_on",
    "gated_by",
    "trust",
    "route_held_for",
    "body",
    "complexity",
    "cron",
    "workflow",
    "due_since",
)


def _project(row: MirroredTask) -> str | None:
    """Return the row's project, or the one it just left (a full row made minimal, off its lists)."""
    if row.project is not None:
        return row.project
    return next(iter(inspect(row).attrs.project.history.deleted or ()), None)


def collect(session: Session) -> None:
    """Note the tasks the flush added, removed or changed, to hint at the commit; a minimal row is on no page."""
    touched = [row for row in (*session.new, *session.deleted) if isinstance(row, MirroredTask)]
    touched += [
        row
        for row in session.dirty
        if isinstance(row, MirroredTask) and any(inspect(row).attrs[name].history.has_changes() for name in SHOWN)
    ]
    pending: dict[str, str] = session.info.setdefault(PENDING_TASKS, {})
    for row in touched:
        if (project := _project(row)) is not None:
            pending[row.key] = project


def take(session: Session) -> dict[str, str]:
    """Return the tasks to hint, by key with their project, and forget them."""
    return session.info.pop(PENDING_TASKS, {})
