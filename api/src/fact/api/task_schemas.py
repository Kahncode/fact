"""What the Tasks page reads: a project's open tasks with their state, and one task's detail with its runs."""

from datetime import datetime

from fact.api.run_schemas import RunOut, RunPR
from fact.api.task_queue import MirroredView, TaskQueue
from fact.core.scheduler import Hold
from fact.core.tasks import TaskState, TaskView
from pydantic import BaseModel, ConfigDict, Field


class TaskRun(BaseModel):
    """The latest run of a task, as a row of the Tasks page shows it, with its change set's PRs (in the list only)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    outcome: str | None
    created_at: datetime
    prs: list[RunPR] = Field(default_factory=list)


class TaskOut(BaseModel):
    """
    One task of the Tasks page: a row of the list, read from the task mirror, or a task's page, read from its tracker.

    `blocked_by` holds the nearest ancestor not marked ready, then the dependencies not done, whatever the state;
    `sub_issues` are the open ones; `url` is the task's page in its tracker (None for a file task); `last_run` is its
    newest run (None for a task fact never ran, and in Mark ready's answer). `effective_priority` and its place in the
    queue (`queue`, `position`, `hold`, `hold_detail`, `task_hold`, `task_hold_detail`: `fact.api.task_queue`) come from the mirror and the scheduler's
    preview; None (and "") where the mirror does not have the task.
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
    effective_priority: str | None = None  # the highest of its own and that of every ready task waiting on it
    queue: TaskQueue | None = None
    position: int | None = None  # its place in the scheduler's start order, from 1, while `queue` is `next`
    hold: Hold | None = None  # the scheduler's: a paused or incompatible project hides the task's own
    hold_detail: str = ""
    task_hold: Hold | None = None  # the task's own hold (needs a person, parent, dependency, failure cap), for display
    task_hold_detail: str = ""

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

    @classmethod
    def mirrored(cls, view: MirroredView) -> TaskOut:
        place = view.place
        fields = view.model_dump(exclude={"place"})
        if place is None:
            return cls(**fields)
        return cls(**fields, **place.model_dump(exclude={"queue"}), queue=place.queue)

    def placed(self, view: MirroredView | None) -> TaskOut:
        """Return the task with its effective priority and its place in the queue, from its mirrored view."""
        if view is None or view.place is None:
            return self
        place = view.place
        return self.model_copy(
            update={
                "effective_priority": view.effective_priority,
                "queue": place.queue,
                "position": place.position,
                "hold": place.hold,
                "hold_detail": place.hold_detail,
                "task_hold": place.task_hold,
                "task_hold_detail": place.task_hold_detail,
            }
        )


class TaskNeeds(BaseModel):
    """What a task held for a person needs: the newest unresolved notification of it or its runs asking for someone."""

    notification_id: int  # the inbox item it is: where a gate's question is answered
    run_id: str | None
    kind: str  # `gate_waiting`, `task_held` or `run_failed`
    title: str
    body: str


class TaskDetail(TaskOut):
    """A task's detail: its body and acceptance criteria (read-only) and every run of it, newest first."""

    body: str
    acceptance_criteria: list[str]
    runs: list[RunOut]
    needs: TaskNeeds | None = None  # what it needs from a person, as far as fact knows; None when nothing asks
