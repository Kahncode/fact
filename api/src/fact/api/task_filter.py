"""
The filters of a project's task list (`GET /api/v1/projects/{project}/tasks`): each one given narrows the list.

With `limit` the list comes in pages (`offset`), as the Tasks page's Finished view reads it while you scroll; the
closed tasks (`scope` closed) come newest closed first.
"""

from datetime import UTC, datetime
from typing import Literal

from fact.api.task_schemas import TaskOut
from fact.core.tasks import TaskState, is_draft
from pydantic import BaseModel, Field

_SCOPES = {"open": frozenset({"open"}), "closed": frozenset({"closed"}), "all": frozenset({"open", "closed"})}


class TaskFilter(BaseModel):
    """The Tasks page's filters; each one given narrows the list."""

    scope: Literal["open", "closed", "all"] = Field(
        "open", description="The mirror's open tasks, its closed ones, or both"
    )
    state: TaskState | None = None
    type: str | None = None  # the work type: `feature`, `bug`, ...
    complexity: str | None = None  # `trivial`, `standard`, ...
    priority: str | None = None  # its own priority: `urgent`, `high`, `medium`, `low`
    label: str | None = Field(None, description="One of its labels, case-insensitive")
    text: str | None = Field(None, description="Case-insensitive, in the key or the title")
    draft: bool | None = Field(None, description="True: only the drafts (New task's); false: none of them")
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

    def matches(self, task: TaskOut) -> bool:
        if (self.state is not None and task.state != self.state) or not self._closed_since(task):
            return False
        fields = ((self.type, task.type), (self.complexity, task.complexity), (self.priority, task.priority))
        if any(wanted is not None and value != wanted.lower() for wanted, value in fields):
            return False
        if self.draft is not None and is_draft(task.key) != self.draft:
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
