"""
The filters, order and page of a project's task list (`GET /api/v1/projects/{project}/tasks`): each one given narrows it.

`fact.api.task_list` writes them as SQL. The closed tasks (`scope` closed) come newest closed first unless `sort` says
otherwise. A closed planning session task, the record of a session, is left out of them unless a state that closed tasks
have is asked for; `scope` all lists everything but a scorer's task (`fact.core.scorers`), a benchmark task
(`fact.core.benchmarks`), an experiment's analysis task (`fact.core.tasks.is_analyze_task`), a gate's chat task
(`fact.core.tasks.gate_of_chat`) and a results chat's (`results_chat_of`), which no list shows.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from fact.core.tasks import TaskState
from pydantic import BaseModel, Field

PAGE_ROWS = 30  # a page of a task list, at most: what the UI loads at a time


class ShownState(StrEnum):
    """A task's one state as the UI shows it (`ui-tasks.md`, Task state), decided from its runs too."""

    idea = "idea"
    planning = "planning"
    planned = "planned"
    ready = "ready"
    running = "running"
    paused = "paused"  # its run is paused (`fact.api.run_holds.paused_runs`)
    needs_you = "needs_you"
    in_review = "in_review"
    done = "done"
    dropped = "dropped"
    closed = "closed"


CLOSED_SHOWN = frozenset({ShownState.done, ShownState.dropped, ShownState.closed})


class QueueGroup(StrEnum):
    """A group of the Queue view (`ui-tasks.md`, Queue), in the page's order."""

    asking = "asking"  # its run waits at a gate for a person
    running = "running"
    paused = "paused"  # its run stopped until capacity comes back
    next = "next"  # in start order, then those joining optimistically
    needs_you = "needs_you"  # held: `fact:needs-human`, or the failure cap
    waiting = "waiting"  # held by dependencies not done
    open_sub_issues = "open_sub_issues"  # a parent waiting only on its own open sub-issues
    parent_not_ready = "parent_not_ready"
    chat_open = "chat_open"
    budget = "budget"  # its project spent the daily budget
    incompatible = "incompatible"
    factory = "factory"
    not_started = "not_started"  # the scheduler does not offer it, or every pool is paused


class TaskSort(StrEnum):
    queue = "queue"  # running, paused, next up in start order, held, not ready, closed
    priority = "priority"  # the scheduler's start order: priority, issues first, then number
    newest = "newest"
    oldest = "oldest"
    title = "title"
    cost = "cost"  # its runs' known cost, the highest first
    closed = "closed"  # newest closed first


class TaskFilter(BaseModel):
    """The Tasks page's filters; each one given narrows the list."""

    scope: Literal["open", "closed", "all"] = Field(
        "open", description="The mirror's open tasks, its closed ones, or both"
    )
    state: TaskState | None = None
    shown_state: ShownState | None = Field(None, description="Its one state as the UI shows it")
    queue_group: QueueGroup | None = Field(None, description="Its group in the Queue view")
    needs_you: bool | None = Field(
        None,
        description="Only the tasks that wait on a person, as the runs list's `needs_you` says, or only the others",
    )
    scheduled: bool | None = Field(None, description="Only the scheduled tasks, or only the others")
    key: list[str] = Field(default_factory=list, max_length=PAGE_ROWS, description="Only these keys, case-insensitive")
    type: str | None = None  # the work type (`feature`, `bug`, ...), or `human`: only a person can do it
    complexity: str | None = None  # `trivial`, `standard`, ...
    priority: str | None = None  # its own priority: `urgent`, `high`, `medium`, `low`
    label: str | None = Field(None, description="One of its labels, case-insensitive")
    text: str | None = Field(None, description="Case-insensitive, in the key or the title")
    closed_since: datetime | None = Field(
        None, description="Only the tasks closed at or after this time (UTC when naive); with `scope` closed or all"
    )
    sort: TaskSort | None = Field(None, description="`closed` for `scope` closed, else `queue`, when omitted")
    limit: int = Field(PAGE_ROWS, ge=1, le=PAGE_ROWS, description="At most this many tasks, from `offset`")
    offset: int = Field(0, ge=0, description="The tasks to skip")

    @property
    def order(self) -> TaskSort:
        return self.sort or (TaskSort.closed if self.scope == "closed" else TaskSort.queue)
