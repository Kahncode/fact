"""
The filters of a project's task list (`GET /api/v1/projects/{project}/tasks`): each one given narrows the list.

With `limit` the list comes in pages (`offset`), as the Tasks page's Finished view reads it while you scroll; the
closed tasks (`scope` closed) come newest closed first. A closed planning session task, the record of a session, is
left out of them unless `state` is `closed` (the Status filter's Closed and Done); `scope` all lists everything, as the
Tasks page filters that list itself, but a scorer's task (`fact.core.scorers`), a benchmark task
(`fact.core.benchmarks`), an experiment's analysis task (`fact.core.tasks.is_analyze_task`) and a gate's chat task
(`fact.core.tasks.is_gate_chat_task`), which no list shows.
"""

from datetime import UTC, datetime
from typing import Literal

from fact.api.task_schemas import TaskOut
from fact.core.benchmarks import is_benchmark_task
from fact.core.scorers import is_scorer_task
from fact.core.tasks import TaskState, is_analyze_task, is_gate_chat_task, is_session_task
from fact.core.types import HUMAN_TYPE
from pydantic import BaseModel, Field

_SCOPES = {"open": frozenset({"open"}), "closed": frozenset({"closed"}), "all": frozenset({"open", "closed"})}


def _shown_type(task: TaskOut) -> str:
    """Return `human` for a task labeled `type:human`, which has no work type, else its work type."""
    human = f"type:{HUMAN_TYPE}" in (label.lower() for label in task.labels)
    return HUMAN_TYPE if human else task.type


class TaskFilter(BaseModel):
    """The Tasks page's filters; each one given narrows the list."""

    scope: Literal["open", "closed", "all"] = Field(
        "open", description="The mirror's open tasks, its closed ones, or both"
    )
    state: TaskState | None = None
    type: str | None = None  # the work type (`feature`, `bug`, ...), or `human`: only a person can do it
    complexity: str | None = None  # `trivial`, `standard`, ...
    priority: str | None = None  # its own priority: `urgent`, `high`, `medium`, `low`
    label: str | None = Field(None, description="One of its labels, case-insensitive")
    text: str | None = Field(None, description="Case-insensitive, in the key or the title")
    closed_since: datetime | None = Field(
        None, description="Only the tasks closed at or after this time (UTC when naive); with `scope` closed or all"
    )
    limit: int | None = Field(None, ge=1, le=200, description="At most this many tasks, from `offset`")
    offset: int = Field(0, ge=0, description="The tasks to skip, with `limit`")

    def _closed_since(self, task: TaskOut) -> bool:
        if self.closed_since is None:
            return True
        since = self.closed_since if self.closed_since.tzinfo else self.closed_since.replace(tzinfo=UTC)
        return task.closed_at is not None and task.closed_at >= since

    @property
    def states(self) -> frozenset[str]:
        """The mirror states `scope` lists."""
        return _SCOPES[self.scope]

    def _hidden(self, task: TaskOut) -> bool:
        """Tell whether the task is a closed session task in the closed list without `state` closed: hidden."""
        closed_list = self.scope == "closed" and self.state != TaskState.closed
        return closed_list and task.state == TaskState.closed and is_session_task(task.key)

    def matches(self, task: TaskOut) -> bool:
        if (self.state is not None and task.state != self.state) or not self._closed_since(task):
            return False
        fields = ((self.type, _shown_type(task)), (self.complexity, task.complexity), (self.priority, task.priority))
        if any(wanted is not None and value != wanted.lower() for wanted, value in fields):
            return False
        # a scorer's task, a benchmark task, an experiment's analysis task and a gate's chat task are internal: never in
        # the Tasks list
        key = task.key
        hidden = is_scorer_task(key) or is_benchmark_task(key) or is_analyze_task(key) or is_gate_chat_task(key)
        if self._hidden(task) or hidden:
            return False
        if self.label is not None and self.label.lower() not in (label.lower() for label in task.labels):
            return False
        return not self.text or self.text.lower() in f"{task.key}\n{task.title}".lower()

    def page(self, tasks: list[TaskOut]) -> list[TaskOut]:
        """Keep the tasks matching, the closed ones newest closed first, and with `limit` only its page."""
        found = [task for task in tasks if self.matches(task)]
        if self.scope == "closed":
            oldest = datetime.min.replace(tzinfo=UTC)
            found.sort(key=lambda task: task.closed_at or oldest, reverse=True)
        return found if self.limit is None else found[self.offset : self.offset + self.limit]
