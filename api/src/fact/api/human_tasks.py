"""
When a human task is due: the run-less `task_held` that brings it to the Inbox (`docs/spec/planning.md`, Human tasks).

A human task (`type:human`, with `fact:needs-human`) is due once everything it depends on is closed and every ancestor
is ready (`fact.api.mirror.compute.human_waits_on`). One whose dependency closed without completing is due too, and its
notification says so (`fact.api.held_notifications.held_body`). Before it is due it shows planned and sends nothing.

`notify_due` is called over the mirror's rows once they are recomputed: after a hydrate (`fact.api.mirror_writes.hydrate`), over
the rows its refresh read (every one the change can move, with what its rules read),
so a write-through that closes its last blocker brings it in at once, and in each sync pass's sweep of its project (`notify_due_of`).
`notify_held` keeps it to one per hold.
"""

from datetime import datetime

from fact.api.held_notifications import Due, held_rows, is_held, notify_held
from fact.api.mirror.compute import Rows, closed_unfinished, human_waits, is_human
from fact.api.mirror.reads import with_blockers
from sqlalchemy.ext.asyncio import AsyncSession


async def notify_due(session: AsyncSession, now: datetime, rows: Rows, project: str | None = None) -> list[str]:
    """Add the `task_held` of each held human task of `rows` (of `project`, when given) now due that has none; return their keys."""
    notified: list[str] = []
    for row in list(rows.values()):
        if project is not None and row.project != project:
            continue
        if row.minimal or not is_human(row) or not is_held(row) or human_waits(row, rows):
            continue
        if await notify_held(session, row, now, Due(tuple(closed_unfinished(row, rows)))):
            notified.append(row.key)
    return notified


async def notify_due_of(session: AsyncSession, now: datetime, project: str) -> list[str]:
    """Do `notify_due` for the project's held tasks: the sweep, reading them and what their rules read alone."""
    return await notify_due(session, now, await with_blockers(session, await held_rows(session, project)), project)
