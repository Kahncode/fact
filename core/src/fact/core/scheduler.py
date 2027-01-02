"""
The scheduler's contract: the candidates `start_next` reads from the task mirror, each pool's load, and why each waits.

`start_next(project)` (`fact.api.scheduler`, in the API process) picks the project's pool that takes its next run
(`fact.core.pool_choice`), reads the project's ready tasks from the task mirror,
orders them with `start_order` (`fact.core.start_queue`: priority, a due scheduled task first, then id), re-reads
each candidate in turn and starts the first still valid through the same code as `POST /runs` with
`scheduled: true`. Every fourth start is kept for a background run (`BackgroundTurn`). No Temporal workflow or activity is involved: Temporal runs only project workflows.

`fact.core.start_queue` says the order of the next starts, for `fact scheduler status`.
"""

from datetime import datetime
from enum import StrEnum

from fact.core.capacity import RunnerSeen
from fact.core.enums import RunTrigger
from fact.core.harness_needs import Needs
from fact.core.harness_pauses import HarnessPause
from fact.core.pool_pause import PoolPause
from fact.core.types import Priority
from pydantic import BaseModel, ConfigDict, Field


class Hold(StrEnum):
    """Why a ready task does not start now."""

    PAUSED = "paused"  # its project is paused (`POST /projects/{p}/pause`): resume it, or start it with Run now
    # its project spent the daily budget (`fact.core.budget`): until 00:00 UTC, or an admin's Lift for today
    BUDGET = "budget"
    NEEDS_HUMAN = "needs_human"  # an issue carrying `fact:needs-human`: held until a person releases it
    DEPENDENCY = "dependency"  # a dependency is not done
    PARENT = "parent"  # an ancestor (parent issue) is not marked ready: its label gates the task
    # a chat on it has a message and is not settled (its planning run open, or it holds a draft): a person settles or
    # discards it, or starts the task with Run now (`fact.api.open_chats`)
    CHAT_OPEN = "chat_open"
    FAILURE_CAP = "failure_cap"  # its last `concurrency.max_failed_runs` runs failed: a person restarts it
    # none of its project's runner pools takes it (`fact.core.pool_choice`):
    CAP = "cap"  # one is at its `max_concurrent_runs`, and no other takes it
    RUNNERS = "runners"  # none has a runner connected with a free slot
    # every one is paused for its run (`fact.core.pool_choice.pause_for`): by a person, by fact, or because every
    # harness one of its sessions can use there reached its usage limit; `paused` is the project's
    POOL_PAUSED = "pool_paused"
    HARNESS = "harness"  # none has the harnesses its run needs: a machine signs in to them, or one that does joins
    INCOMPATIBLE = "incompatible"  # its project's `fact` range excludes this fact version: the worker refuses it
    # a factory problem refuses its project (a runner pool the factory lacks, a `fact` range only a newer fact
    # satisfies): no change in the project fixes it, whoever runs the factory does (its card is on Home)
    FACTORY = "factory"
    HALTED = "halted"  # a factory admin halted the factory (`fact.api.factory_halt`): nothing new starts until released
    # a hosted deploy prepared a breaking upgrade (`fact.api.upgrade_hold`): nothing new starts until it ends
    UPGRADING = "upgrading"


KEPT_EVERY = 4  # while ready tasks wait, one start in this many is kept for a background run


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class ReadyTask(_Model):
    """A ready task of the task mirror with no run in progress and none that ended otherwise."""

    project: str
    task_key: str
    task_id: str
    priority: Priority = "medium"
    due: bool = False  # a scheduled task whose fire no run consumed yet: before every other task of its priority
    waiting_on: list[str] = Field(default_factory=list)  # dependencies not done yet
    waits_on_hidden: bool = False  # waits on a linked issue fact cannot see, which `waiting_on` cannot name
    gated_by: str | None = None  # the nearest ancestor not marked ready
    failed_runs: int = 0  # failed runs in a row, counted since the last run a person started
    last_run_id: str | None = None  # its newest counted run, if any
    hold: Hold | None = (
        None  # PAUSED, BUDGET, FACTORY, INCOMPATIBLE, NEEDS_HUMAN, PARENT, DEPENDENCY or FAILURE_CAP, from the mirror
    )
    # the task's own hold (NEEDS_HUMAN, PARENT, DEPENDENCY or FAILURE_CAP), whatever holds its whole project: `hold`
    # names the project's first (PAUSED, BUDGET, FACTORY, INCOMPATIBLE), which is what the scheduler reads; this is for display
    task_hold: Hold | None = None
    # when a scheduled start called its `route` hook, whose answer it still waits for (`fact.api.kept_routes`); no hold:
    # the task keeps its turn, and `start_next` reads the answer
    route_called_at: datetime | None = None
    # what the workflow its run takes needs, once known (it names it, or `route` last chose it); empty: any pool
    needs: Needs = ()
    incompatible: str = ""  # why this fact cannot run its project (`project_config.incompatible`), with INCOMPATIBLE


class ProjectLoad(_Model):
    project: str
    active: int  # runs queued, running or waiting
    more_ready: int = 0  # its ready tasks past the first ones the preview reads (`fact.api.candidates.PREVIEWED`)


class PoolLoad(_Model):
    """A runner pool, keyed `<project>/<pool>`: its priority, its cap, its runs and its runners."""

    pool: str
    project: str  # its owner, the only project it serves
    pool_type: str
    priority: int = 0  # among its project's pools: a slot goes to the highest that can take the run
    max_concurrent_runs: int | None  # None: no cap, its runners' free slots alone limit it
    active: int = 0  # its runs queued, running or waiting: those whose last slot was one of its
    slots: int = 0  # the runs holding one of its slots: what `max_concurrent_runs` counts
    granted_at: datetime | None = None  # when it was last given a run: between equals, the longest ago is next
    runners: list[RunnerSeen] = Field(default_factory=list)  # its connected runners, as their heartbeats say
    hold: str = ""  # why its runners take no new run (`capacity_hold`): none connected, none free
    pause: PoolPause | None = None  # its own pause, while it holds (`fact.core.pool_pause`)
    # its harnesses paused now: what holds a run is `fact.core.pool_choice.pause_for`, never `pause` alone
    harness_pauses: list[HarnessPause] = Field(default_factory=list)


class SlotRequest(_Model):
    """A run asking for a slot, its long wait over or a restart: granted before any new task, oldest first."""

    run_id: str
    project: str
    task_key: str
    asked_at: datetime
    # who started the run and when: a pause does not hold one a person started while the pool was already paused
    by_person: bool = False
    created_at: datetime | None = None
    built_in: bool = False  # its workflow is fact's own, which a `github` pool's job never serves
    kept_pool: str | None = None  # the key of the one pool it runs on; None: any of its project's
    # the harnesses its sessions run on, by its own version, and its next one's when it said; empty: any pool
    needs: Needs = ()

    def held_by(self, pause: PoolPause) -> bool:
        """Whether `pause` holds the run (`PoolPause.holds`); always one kept to its pool, which waits for it."""
        by_person = self.by_person and self.kept_pool is None
        return pause.holds(by_person=by_person, created_at=self.created_at or self.asked_at)


class BackgroundRun(_Model):
    """The background run a project would start next: a scoring run's or a benchmark run's task."""

    task_key: str
    trigger: RunTrigger  # `score` or `benchmark`
    kept_pool: str | None = None  # the key of the one pool it runs on, a comparison's setup's; None: by priority
    needs: Needs = ()  # as `ReadyTask.needs`


class BackgroundTurn(_Model):
    """
    Whether a project's next start is kept for a background run (`docs/spec/scheduling.md`, Background runs).

    Read from the project's latest starts, never counted in memory: `start_next` and the preview both decide with
    `kept_before`.
    """

    tasks_since: int = (
        0  # the latest starts that were tasks, since a background run's; `KEPT_EVERY - 1` at most is read
    )
    going: bool = False  # a background run goes: no second one is started before a ready task
    asking: bool = False  # a run any pool may take asks for its slot back and has none yet
    due: frozenset[str] = frozenset()  # the keys of the due scheduled tasks nothing holds
    run: BackgroundRun | None = None  # the one that would start; the preview's alone, as `start_next` just starts it

    def kept_before(self, task: ReadyTask) -> bool:
        """Whether a waiting background run starts before `task`, the project's first in start order."""
        if self.going or self.asking or self.due or task.priority == "urgent":
            return False
        return self.tasks_since >= KEPT_EVERY - 1

    def after(self, task: ReadyTask) -> BackgroundTurn:
        """Return the turn once `task` started."""
        return self.model_copy(update={"tasks_since": self.tasks_since + 1, "due": self.due - {task.task_key}})


class ReadyTasks(_Model):
    """The mirror's ready tasks, each project's active runs, each pool's load, and the runs asking for a slot."""

    tasks: list[ReadyTask] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(default_factory=list)
    pools: list[PoolLoad] = Field(default_factory=list)
    requests: list[SlotRequest] = Field(default_factory=list)  # oldest first
    # by project, where a background run waits and may get a kept start among the tasks
    turns: dict[str, BackgroundTurn] = Field(default_factory=dict)


class PlannedTask(_Model):
    task: ReadyTask
    hold: Hold | None = None  # None: `start_next` would start it
    detail: str = ""  # why it waits: its hold's reason, or with none, that its route answer has not come yet
    pool: str | None = None  # the key of the pool it would run on; None while it is held


class PlannedBackground(_Model):
    """A background run given the start kept for it, before a ready task."""

    project: str
    run: BackgroundRun
    before: str  # the key of the ready task it goes before
    hold: Hold | None = None  # None: `start_next` would start it; else why no pool of its project takes it
    detail: str = ""
    pool: str | None = None


class PlannedRequest(_Model):
    request: SlotRequest
    hold: Hold | None = None  # None: `start_next` would grant it a slot; else why no pool of its project gives one
    detail: str = ""
    pool: str | None = None  # the key of the pool it would be granted a slot in; None while it is held
