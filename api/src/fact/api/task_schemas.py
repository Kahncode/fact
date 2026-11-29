"""What the Tasks page reads: a project's open tasks with their state, and one task's detail with its runs."""

from datetime import datetime

from fact.api.run_schemas import RunOut
from fact.core.tasks import TaskState, TaskView
from pydantic import BaseModel, ConfigDict


class TaskRun(BaseModel):
    """The latest run of a task, as a row of the Tasks page shows it."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    outcome: str | None
    created_at: datetime


class TaskOut(BaseModel):
    """
    One row of the Tasks page, as the task source has it now (never the mirror).

    `blocked_by` holds the nearest ancestor not marked ready, then the dependencies not done, whatever the state;
    `sub_issues` are the open ones; `url` is the task's page in its tracker (None for a file task); `last_run` is its
    newest run (None for a task fact never ran, and in Mark ready's answer).
    """

    key: str
    id: str
    title: str
    state: TaskState
    blocked_by: list[str]
    labels: list[str]
    type: str
    complexity: str
    priority: str
    depends_on: list[str]
    parent: str | None
    sub_issues: list[str]
    url: str | None
    last_run: TaskRun | None = None

    @classmethod
    def of(cls, view: TaskView) -> TaskOut:
        task = view.task
        return cls(
            key=task.key,
            id=task.id,
            title=task.title,
            state=view.state,
            blocked_by=list(view.blocked_by),
            labels=list(view.labels),
            type=task.type,
            complexity=task.complexity,
            priority=task.priority,
            depends_on=list(task.depends_on),
            parent=view.parent,
            sub_issues=list(view.sub_issues),
            url=view.url,
        )


class TaskDetail(TaskOut):
    """A task's detail: its body and acceptance criteria (read-only) and every run of it, newest first."""

    body: str
    acceptance_criteria: list[str]
    runs: list[RunOut]
