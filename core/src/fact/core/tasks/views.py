"""
A task as the Tasks page shows it (`docs/spec/ui-tasks.md`, Tasks): the task, its state and its relations.

`open_state` is the one rule that decides a task's state, whatever its source: closed, then held for a person (the
`fact:needs-human` label, but for a human task not due yet, which is planned while it waits), then running (a run of fact's is queued, running or waiting: the caller passes those keys
in, from the runs in the database; no label says it), then, for a task not marked ready, idea (labeled `fact:idea`:
not planned yet) or planned; a task marked ready is blocked (an ancestor not marked ready, or a dependency not done),
else ready, even one that still carries `fact:idea`. `blocked` stays in the published API; the UI shows it as a ready task with what holds it.
"""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from fact.core.types import Task


class TaskState(StrEnum):
    needs_human = "needs_human"
    running = "running"
    idea = "idea"
    ready = "ready"
    blocked = "blocked"
    planned = "planned"
    closed = "closed"


@dataclass(frozen=True)
class TaskView:
    """
    A task with its state, what blocks it, its labels, parent, open sub-issues and the URL of its page in the tracker.

    `blocked_by` lists the nearest ancestor not marked ready (first, when there is one) and the dependencies not done,
    whatever the state; the state is `blocked` only when nothing earlier in `open_state`'s order applies.
    """

    task: Task
    state: TaskState
    blocked_by: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()
    parent: str | None = None
    sub_issues: tuple[str, ...] = ()
    url: str | None = None
    waits_on_hidden: bool = False  # it waits on a linked issue fact cannot see, which `blocked_by` cannot name


def is_running(key: str, running: Collection[str]) -> bool:
    """Whether `key` is among the keys of the tasks with an active run (keys compare case-insensitively)."""
    return key.lower() in {k.lower() for k in running}


def open_state(  # noqa: PLR0913 - one flag per fact the state is decided from
    *,
    closed: bool,
    needs_human: bool,
    running: bool,
    ready: bool,
    blocked_by: Collection[str],
    idea: bool = False,
    human_waits: bool = False,
    waits_on_hidden: bool = False,
) -> TaskState:
    """
    Decide a task's state, in this order: closed, needs_human, running, idea and planned (not `ready`), blocked, ready.

    `human_waits`: a human task (`type:human`) not due yet, a dependency still open or an ancestor not ready: it is
    planned until then, never held (`docs/spec/planning.md`, Human tasks). A human task is never `ready`.
    `waits_on_hidden`: it waits on a linked issue fact cannot see, which blocks it as one of `blocked_by` does.
    """
    if closed:
        return TaskState.closed
    if needs_human and not human_waits:
        return TaskState.needs_human
    if running:
        return TaskState.running
    if not ready:
        return TaskState.idea if idea else TaskState.planned
    return TaskState.blocked if blocked_by or waits_on_hidden else TaskState.ready
