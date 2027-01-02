"""What the Tasks page reads: a project's open tasks with their state, and one task's detail with its runs."""

from datetime import datetime
from typing import Literal

from fact.api.chat_about_schemas import ChatAbout
from fact.api.run_now_rule import run_now_refusal
from fact.api.run_schemas import CurrentStage, RunOut, RunPR, TaskNeeds
from fact.api.task_filter import QueueGroup, ShownState
from fact.api.task_queue import MirroredView, TaskQueue
from fact.api.task_run_waits import RunWait
from fact.api.task_totals import TaskTotals
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.pool_pause import RunPause
from fact.core.scheduler import Hold
from fact.core.tasks import TaskState, TaskView
from pydantic import BaseModel, ConfigDict, Field


class TaskRun(BaseModel):
    """The last run of a task (`TaskOut.last_run`), as a row of the Tasks page shows it, with its change set's PRs (in the list only)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: RunStatus
    outcome: RunOutcome | None
    created_at: datetime
    started_at: datetime | None = None  # None until it starts
    trigger: RunTrigger | None = None  # `plan` for a planning run: the UI shows its task `Planning` while it goes
    prs: list[RunPR] = Field(default_factory=list)
    # while it goes (the list only): the stage it is at, and what it waits for (`fact.api.task_run_waits`)
    stage: CurrentStage | None = None
    waiting_for: RunWait | None = None
    paused: RunPause | None = None  # what paused it, while it is
    # a planning run's: its chat is still open, the run going or holding a draft (`fact.api.task_chat_runs`); None for
    # any other run
    chat_open: bool | None = None


class TaskSchedule(BaseModel):
    """
    A scheduled task's schedule (`fact.api.task_schedules`): its cron, its next fire and its file.

    `next_fire` is read from its Temporal Schedule, else computed from the cron when Temporal cannot be read
    (`next_fire_from` says which); `file_url` is the file on the home's default branch on GitHub.
    """

    cron: str  # 5 fields, UTC
    next_fire: datetime | None
    next_fire_from: Literal["temporal", "cron"]
    file: str  # `.fact/schedules/<name>.yaml`, in the project's home repository
    file_url: str


class RelatedTask(BaseModel):
    """Another task of the project a row names: one it waits on, or one that waits on it."""

    key: str
    shown_state: ShownState


class TaskOut(BaseModel):
    """
    One task of the Tasks page: a row of the list, read from the task mirror, or a task's page, read from its tracker.

    `blocked_by` holds the nearest ancestor not marked ready, then the dependencies not done, whatever the state;
    `sub_issues` are the open ones; `url` is the task's page in its tracker (None for an internal task); `last_run` is the
    run its state is read from: a work run going, else a chat's going, else its newest (None for a task fact never ran, and in Mark ready's answer). Its place in the
    queue (`queue`, `position`, `hold`, `hold_detail`, `task_hold`, `task_hold_detail`: `fact.api.task_queue`) comes from the mirror and the scheduler's
    preview; None (and "") where the mirror does not have the task. `totals` adds up every run of it (`fact.api.task_totals`;
    None in Mark ready's and Release's answers). `waiting_on`, `gated_by` and `failed_runs` (with `max_failed_runs`) are
    the structured parts of the holds, from which the UI writes its own words; `hold_detail` and `task_hold_detail`
    stay for API readers.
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
    # its newest run that is not a chat's, when `last_run` is one: why a held task is held (`fact.api.task_chat_runs`)
    last_work_run: TaskRun | None = None
    queue: TaskQueue | None = None
    position: int | None = None  # its place in the scheduler's start order, from 1, while `queue` is `next`
    hold: Hold | None = None  # the scheduler's: a paused or incompatible project hides the task's own
    hold_detail: str = ""
    task_hold: Hold | None = None  # the task's own hold (needs a person, parent, dependency, failure cap), for display
    task_hold_detail: str = ""
    totals: TaskTotals | None = None
    waiting_on: list[str] = Field(default_factory=list)  # its dependencies not done (from the mirror)
    # it waits on a linked issue GitHub shows it has but not which, in a repository fact cannot see: no key names it
    waits_on_hidden: bool = False
    gated_by: str | None = None  # its nearest ancestor not marked ready (from the mirror)
    failed_runs: int = 0  # its failed runs in a row, toward the failure cap, while it is in the scheduler's preview
    max_failed_runs: int | None = None  # the failure cap, with `failed_runs`
    # a closed task's, from the mirror: `completed`, `not_planned`, `duplicate`, `dropped` (an internal task's), or
    # `deleted` and `transferred` (its tracker no longer has it), and when it closed (None for a row mirrored before
    # fact kept it)
    close_reason: str | None = None
    closed_at: datetime | None = None
    schedule: TaskSchedule | None = None  # a scheduled task's (`fact:<project>/<name>`); None for any other task
    # a task held only by tasks that run, are next up or join before it: it joins Next up after them, at this place
    # (`fact.api.optimistic_queue`), among the first tasks the preview reads
    optimistic_position: int | None = None
    after: list[str] = Field(default_factory=list)  # with `optimistic_position`: the tasks it comes after
    blocks: list[str] = Field(default_factory=list)  # the project's open tasks that wait on it, in the list or its page
    related: list[RelatedTask] = Field(default_factory=list)  # those of `blocked_by` and `blocks` the mirror holds
    # why a person may not start it now, in the words `POST /runs` refuses it with; None when Run now may
    run_now_refusal: str | None = None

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
            waits_on_hidden=view.waits_on_hidden,
            run_now_refusal=run_now_refusal(
                task.key,
                view.labels,
                closed=view.state == TaskState.closed,
                running=view.state == TaskState.running,
                gated_by=None,  # a source's view names its gate first in `blocked_by`
                waiting_on=view.blocked_by,
                waits_on_hidden=view.waits_on_hidden,
            ),
        )

    @classmethod
    def mirrored(cls, view: MirroredView) -> TaskOut:
        place = view.place
        fields = view.model_dump(exclude={"place"})
        if place is None:
            return cls(**fields)
        return cls(**fields, **place.model_dump(exclude={"queue"}), queue=place.queue)

    def placed(self, mirrored: TaskOut) -> TaskOut:
        """Return the task with its place in the queue and its relations, as its mirrored row says."""
        if mirrored.queue is None:
            return self
        return self.model_copy(update={name: getattr(mirrored, name) for name in _FROM_MIRROR})


# what only the mirror and the scheduler's preview know of a task its tracker shows
_FROM_MIRROR = (
    "queue",
    "position",
    "hold",
    "hold_detail",
    "task_hold",
    "task_hold_detail",
    "failed_runs",
    "max_failed_runs",
    "waiting_on",
    "waits_on_hidden",
    "gated_by",
    "optimistic_position",
    "after",
    "blocks",
    "related",
    "run_now_refusal",
)


class TaskPage(BaseModel):
    """A page of the project's tasks matching a filter, and how many match it."""

    tasks: list[TaskOut]
    total: int  # in the filter's `scope`
    open: int  # the open tasks matching the filter, whatever its `scope`
    closed: int  # the closed ones


class QueueGroupCount(BaseModel):
    group: QueueGroup
    count: int


class QueueSummary(BaseModel):
    """The Queue view's groups, each listed by `GET /projects/{project}/tasks?queue_group=`."""

    groups: list[QueueGroupCount]  # those with a task, in the view's order; `next` without the optimistic ones
    optimistic: int = 0  # the tasks `next` lists after those the scheduler would start now
    hold: Hold | None = None  # what holds the whole project: paused, budget, incompatible, factory or pool_paused
    open_tasks: int = 0  # every open task of the project, in the queue or not


class PlannedBy(BaseModel):
    """The planning session that created a task (`fact.api.task_planned_by`): its run and the run's task, the session."""

    run: str
    task_key: str


class TaskDetail(TaskOut):
    """A task's detail: its body and acceptance criteria (read-only) and every run of it, newest first."""

    body: str
    body_author: str | None = None  # who wrote a session task's body, its chat's first message; None for any other task
    chat_about: ChatAbout | None = None  # what a session task's chat was opened on; None: nothing in particular
    acceptance_criteria: list[str]
    runs: list[RunOut]
    needs: TaskNeeds | None = None  # what it needs from a person, as far as fact knows; None when nothing asks
    planned_by: PlannedBy | None = None  # the planning session whose commit created it; None for any other task
    can_benchmark: bool = False  # it can be added to the benchmarks (`fact.api.benchmark_eligibility`)
