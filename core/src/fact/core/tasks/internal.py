"""
The internal task source: tasks whose source is the factory itself, keyed `fact:<project>/<name>` (`12-integrations.md`).

A scheduled task (`.fact/schedules/<name>.yaml`) is one, and so is a task fact creates itself (`fact.api.internal_tasks`,
such as a project's onboarding), which has a body and may have a subject. Its row in the task mirror is its truth, not
a cache, so the write-backs that do anything are its labels (`fact:needs-human`, the hold) and its closing, which
`InternalTasks` writes on the row: in the API on the database, in the worker through the API. There is no tracker to
comment on, no status, no context section and no PR links. A scheduled task is never closed: `InternalTasks.close`
leaves its row open (a `merged` end leaves it free for its next fire), and it is closed only once its row is gone. A
created task's `close` closes its row with the reason. `fact:running` is retired and never written here.
"""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Protocol

from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.tasks.base import DROPPED, TaskStatus
from fact.core.tasks.views import TaskView, is_running, open_state
from fact.core.types import PRRef, Task

log = get_logger(__name__)

RUNNING = "fact:running"  # `fact.core.tasks.events.RUNNING`, which imports this package


@dataclass(frozen=True)
class InternalTask:
    """
    An internal task as its row has it: the task, its labels, whether it may run and whether it is closed.

    A scheduled task may run while due, a created one while open; only a created one is ever closed.
    """

    task: Task
    labels: tuple[str, ...] = ()
    ready: bool = False
    closed: bool = False


class InternalTasks(Protocol):
    """Where internal tasks live: the task mirror's rows."""

    async def read(self, key: str) -> InternalTask | None:
        """Return the task, or None when it has no row."""
        ...

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        """Add and remove labels on the task's row (case-insensitively); a task without a row changes nothing."""
        ...

    async def close(self, key: str, reason: str) -> None:
        """Close a created task's row with `reason`; a scheduled task's row, or a task without one, is left as it is."""
        ...


class InternalTaskSource:
    """`TaskSource` over `InternalTasks`: reads the row, writes its labels and closes it; the rest does nothing."""

    def __init__(self, tasks: InternalTasks) -> None:
        self._tasks = tasks

    async def not_ready_ancestor(self, key: str) -> str | None:
        """None: internal tasks have no parents."""
        del key
        return None

    async def get(self, key: str) -> Task | None:
        found = await self._tasks.read(key)
        return found.task if found else None

    async def deps_done(self, task: Task) -> bool:
        """Return True: an internal task has no dependencies."""
        del task
        return True

    async def list_open(self, running: Collection[str] = ()) -> list[TaskView]:
        """Return nothing: internal tasks are listed from the task mirror, never through their source."""
        del running
        return []

    async def view(self, key: str, running: Collection[str] = ()) -> TaskView | None:
        found = await self._tasks.read(key)
        if found is None:
            return None
        needs_human = any(n.lower() == NEEDS_HUMAN for n in found.labels)
        state = open_state(
            closed=found.closed,
            needs_human=needs_human,
            running=is_running(key, running),
            ready=found.ready,
            blocked_by=(),
        )
        return TaskView(task=found.task, state=state, labels=found.labels)

    async def untrusted(self, key: str) -> None:
        """Never: an internal task's text comes from the repository or from fact."""
        del key

    async def is_closed(self, key: str) -> bool:
        """Tell whether the task is closed: a created one closed on its row, or the row gone (a schedule's file too)."""
        found = await self._tasks.read(key)
        return found is None or found.closed

    async def comment(self, key: str, text: str, marker: str | None = None) -> None:
        del text, marker
        log.info("task_write_back_skipped", source="internal", action="comment", task_key=key)

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        kept = [n for n in add if n.lower() != RUNNING]
        dropped = [n for n in remove if n.lower() != RUNNING]
        if kept or dropped:
            await self._tasks.set_labels(key, kept, dropped)

    async def write_context(self, key: str, section: str) -> None:
        del section
        log.info("task_write_back_skipped", source="internal", action="write_context", task_key=key)

    async def advance_status(self, key: str, status: TaskStatus) -> None:
        log.info("task_write_back_skipped", source="internal", action="advance_status", task_key=key, status=status)

    async def link_prs(self, key: str, prs: list[PRRef], marker: str | None = None) -> None:
        del marker
        log.info("task_write_back_skipped", source="internal", action="link_prs", task_key=key, prs=len(prs))

    async def close(self, key: str, reason: str = "completed") -> None:
        """Close a created task's row with `reason`; a scheduled task is never closed (its rows leave it open)."""
        await self._tasks.close(key, reason)

    async def drop(self, key: str, comment: str) -> None:
        """Close a created task's row `dropped`: it has no comments, so `comment` is only logged."""
        log.info("task_write_back_skipped", source="internal", action="drop_comment", task_key=key, chars=len(comment))
        await self._tasks.close(key, DROPPED)
