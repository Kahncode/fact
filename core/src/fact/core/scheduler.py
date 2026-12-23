"""
The scheduler's contract: the candidates `start_next` reads from the task mirror, how it orders them, and why each waits.

`start_next(pool)` (`fact.api.scheduler`, in the API process) reads the pool's ready tasks from the task mirror,
orders them with `start_order` (effective priority, stored in the mirror, then id), re-reads
each candidate in turn and starts the first still valid through the same code as `POST /runs` with
`scheduled: true`. No Temporal workflow or activity is involved: Temporal runs only project workflows. `SCHEDULE_ID`
names the Temporal Schedule that ran the scheduler before; the worker deletes it at start when a dev Temporal database
still has it.

`plan` is `fact scheduler status`: every candidate in start order and why each one waits, if it does. It is pure and
deterministic. Each project's candidates are ordered on their own; the projects take turns, the one with the fewest
active runs first (then by name), each offering its next task into its runner pool's free slots: a pool serves one project alone
(`fact.core.pools`), and a new task starts only within its `max_concurrent_runs` and the free slots the pool's connected
runners advertise (`fact.core.capacity`), and never while the pool is paused (POOL_PAUSED, `fact.core.pool_pause`).
A run asking for a slot is listed by its pool's cap alone: which of them a paused pool holds is the API's to decide
when it grants them (`fact.api.run_holds`).
"""

from collections import deque
from collections.abc import Callable, Sequence
from datetime import datetime
from enum import StrEnum

from fact.core.capacity import RunnerSeen, capacity_hold, free_slots
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.holds import NEEDS_HUMAN, RELEASE_HINT
from fact.core.pool_pause import PoolPause
from fact.core.pools import GITHUB_POOL
from fact.core.types import PRIORITIES, Priority
from pydantic import BaseModel, ConfigDict, Field

SCHEDULE_ID = "fact-scheduler"  # the retired Temporal Schedule, deleted by the worker at start


class Hold(StrEnum):
    """Why a ready task does not start now."""

    PAUSED = "paused"  # its project is paused (`POST /projects/{p}/pause`): resume it, or start it with Run now
    # its project spent its daily budget (`fact.core.budget`): until 00:00 UTC, or an admin's Lift for today
    BUDGET = "budget"
    NEEDS_HUMAN = "needs_human"  # an issue carrying `fact:needs-human`: a person removes it or starts it with Run now
    DEPENDENCY = "dependency"  # a dependency is not done
    PARENT = "parent"  # an ancestor (parent issue) is not marked ready: its label gates the task
    # a chat on it has a message and is not settled (its planning run open, or it holds a draft): a person settles or
    # discards it, or starts the task with Run now (`fact.api.open_chats`)
    CHAT_OPEN = "chat_open"
    FAILURE_CAP = "failure_cap"  # its last `concurrency.max_failed_runs` runs failed: a person restarts it
    CAP = "cap"  # the project's runner pool is at its `max_concurrent_runs`
    RUNNERS = "runners"  # no runner of its pool is connected with a free slot
    # its runner pool is paused (`fact.core.pool_pause`): its runners' account is inside its usage reserve, or a person
    # paused it; `paused` is the project's
    POOL_PAUSED = "pool_paused"
    INCOMPATIBLE = "incompatible"  # its project's `fact` range excludes this fact version: the worker refuses it
    # a factory problem refuses its project (a runner pool the factory lacks, a `fact` range only a newer fact
    # satisfies): no change in the project fixes it, whoever runs the factory does (its card is on Home)
    FACTORY = "factory"
    HALTED = "halted"  # a factory admin halted the factory (`fact.api.factory_halt`): nothing new starts until released
    # a hosted deploy prepared a breaking upgrade (`fact.api.upgrade_hold`): nothing new starts until it ends
    UPGRADING = "upgrading"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class ReadyTask(_Model):
    """A ready task of the task mirror with no run in progress and none that ended otherwise."""

    project: str
    task_key: str
    task_id: str
    priority: Priority = "medium"
    effective_priority: Priority = "medium"  # the highest of its own and that of every ready task waiting on it
    waiting_on: list[str] = Field(default_factory=list)  # dependencies not done yet
    gated_by: str | None = None  # the nearest ancestor not marked ready
    failed_runs: int = 0  # failed runs in a row, counted since the last run a person started
    last_run_id: str | None = None  # its newest counted run, if any
    hold: Hold | None = (
        None  # PAUSED, BUDGET, FACTORY, INCOMPATIBLE, NEEDS_HUMAN, PARENT, DEPENDENCY or FAILURE_CAP, from the mirror
    )
    # the task's own hold (NEEDS_HUMAN, PARENT, DEPENDENCY or FAILURE_CAP), whatever holds its whole project: `hold`
    # names the project's first (PAUSED, BUDGET, FACTORY, INCOMPATIBLE), which is what the scheduler reads; this is for display
    task_hold: Hold | None = None
    incompatible: str = ""  # why this fact cannot run its project (`project_config.incompatible`), with INCOMPATIBLE


class ProjectLoad(_Model):
    project: str
    pool: str  # the key of the runner pool it uses
    active: int  # runs queued, running or waiting


class PoolLoad(_Model):
    """A runner pool, keyed `<project>/<pool>`: its cap and the active runs of its project."""

    pool: str
    pool_type: str
    max_concurrent_runs: int
    active: int  # runs queued, running or waiting, of the project using the pool
    slots: int = 0  # the runs holding one of its slots: what `max_concurrent_runs` counts
    projects: list[str] = Field(default_factory=list)  # the registered projects naming it
    runners: list[RunnerSeen] = Field(default_factory=list)  # its connected runners, as their heartbeats say
    hold: str = ""  # why its runners take no new run (`capacity_hold`): none connected, none free
    pause: PoolPause | None = None  # its pause, while it holds (`fact.core.pool_pause`)


class SlotRequest(_Model):
    """A run whose long wait ended with work to do, asking for a slot: granted before any new task, oldest first."""

    run_id: str
    project: str
    task_key: str
    asked_at: datetime


class ReadyTasks(_Model):
    """The mirror's ready tasks, each project's active runs, each pool's load, and the runs asking for a slot."""

    tasks: list[ReadyTask] = Field(default_factory=list)
    projects: list[ProjectLoad] = Field(default_factory=list)
    pools: list[PoolLoad] = Field(default_factory=list)
    requests: list[SlotRequest] = Field(default_factory=list)  # oldest first


class PlannedTask(_Model):
    task: ReadyTask
    hold: Hold | None = None  # None: `start_next` would start it
    detail: str = ""


class PlannedRequest(_Model):
    request: SlotRequest
    hold: Hold | None = None  # None: `start_next` would grant it a slot; CAP: its pool has none free
    detail: str = ""


class RunRecord(_Model):
    """One counted run of a task, for `run_history_hold`."""

    status: RunStatus
    outcome: RunOutcome | None = None
    trigger: RunTrigger = RunTrigger.MANUAL
    run_id: str = ""


UNATTENDED = (RunTrigger.SCHEDULER, RunTrigger.SCORE)  # the triggers no person starts: their failures add up


def run_history_hold(newest_first: Sequence[RunRecord], max_failed: int) -> tuple[bool, int, Hold | None]:
    """
    `(offered, failed_runs, hold)` for a task with these runs.

    Not offered: a run is in progress. A run end the scheduler does not retry holds the task by its `fact:needs-human`
    label, which such run ends add, so the history holds nothing but the failure count. A task whose last runs failed
    is offered again, held by FAILURE_CAP once `max_failed` failed in a row; the count stops at the newest run that did
    not fail and at the newest run a person started, so Run now resets it (a scheduled or a scoring run is no one's).
    """
    if any(record.status != RunStatus.FINISHED for record in newest_first):
        return False, 0, None
    failed = 0
    for record in newest_first:
        if record.outcome != RunOutcome.FAILED:
            break
        failed += 1
        if record.trigger not in UNATTENDED:  # a person started it
            break
    return True, failed, Hold.FAILURE_CAP if failed >= max_failed else None


def start_order(task: ReadyTask) -> tuple[int, int, str]:
    """Effective priority, then the issue number (an internal task after every issue), then id."""
    number = int(task.task_id) if task.task_id.isdigit() else 1 << 30
    return PRIORITIES.index(task.effective_priority), number, task.task_id


FACTORY_HELD = "held by a factory problem: see Home"  # the Refusals card, on Home, says what and who fixes it

_HELD_DETAIL: dict[Hold, Callable[[ReadyTask], str]] = {
    Hold.PAUSED: lambda t: (
        f"project {t.project} is paused: resume it, or start the task with Run now on its Tasks page"
    ),
    Hold.BUDGET: lambda t: f"project {t.project} spent its daily budget: held until 00:00 UTC, or an admin lifts it",
    Hold.INCOMPATIBLE: lambda t: t.incompatible,
    Hold.FACTORY: lambda _: FACTORY_HELD,
    Hold.NEEDS_HUMAN: lambda _: f"carries `{NEEDS_HUMAN}`: {RELEASE_HINT}",
    Hold.PARENT: lambda t: f"waits for its ancestor {t.gated_by} to be marked ready",
    Hold.DEPENDENCY: lambda t: "waits on " + ", ".join(t.waiting_on),
    Hold.CHAT_OPEN: lambda _: (
        "a chat is open on it: settle or discard the chat, or start it with Run now on its Tasks page"
    ),
    Hold.FAILURE_CAP: lambda t: f"{t.failed_runs} failed runs in a row: start it with Run now on its Tasks page",
}


def hold_detail(task: ReadyTask, hold: Hold | None) -> str:
    """Say why `hold` holds the task, and how to release it; "" for none."""
    detail = _HELD_DETAIL.get(hold) if hold else None
    return detail(task) if detail else ""


def _held_detail(task: ReadyTask) -> str:
    return hold_detail(task, task.hold)


class _Slots:
    """
    The free slots of each runner pool, taken as `queue` gives them out, and each project's active runs.

    `free` is under the pool's cap, `capacity` what its connected runners advertise: a new task needs both.
    """

    def __init__(self, ready: ReadyTasks) -> None:
        self.pool_of = {p.project: p.pool for p in ready.projects}
        self.active = {p.project: p.active for p in ready.projects}
        self.caps = {p.pool: p.max_concurrent_runs for p in ready.pools}
        self.free = {p.pool: p.max_concurrent_runs - p.slots for p in ready.pools}
        # a `github` pool's runs each dispatch their own job: only its cap counts
        self.capacity = {
            p.pool: p.max_concurrent_runs if p.pool_type == GITHUB_POOL else free_slots(p.runners) for p in ready.pools
        }
        self.runners = {p.pool: p.runners for p in ready.pools}
        self.pauses = {p.pool: p.pause for p in ready.pools if p.pause is not None}

    def _full(self, project: str) -> str:
        """Take a free slot of the project's pool; why there is none, or "" once taken."""
        pool = self.pool_of.get(project, "")
        if self.free.get(pool, 0) <= 0:
            return f"runner pool {pool} max_concurrent_runs {self.caps.get(pool, 0)} reached"
        self.free[pool] -= 1
        return ""

    def grant(self, request: SlotRequest) -> PlannedRequest:
        """Give a run asking for a slot the next free one under the cap: it keeps its workspace, so its runner slot."""
        if full := self._full(request.project):
            return PlannedRequest(request=request, hold=Hold.CAP, detail=full)
        return PlannedRequest(request=request)

    def take(self, task: ReadyTask) -> PlannedTask:
        pool = self.pool_of.get(task.project, "")
        if (pause := self.pauses.get(pool)) is not None:
            return PlannedTask(task=task, hold=Hold.POOL_PAUSED, detail=pause.detail())
        if self.free.get(pool, 0) > 0 and self.capacity.get(pool, 0) <= 0:
            runners = self.runners.get(pool, [])
            detail = capacity_hold(pool, runners, taken=free_slots(runners))
            return PlannedTask(task=task, hold=Hold.RUNNERS, detail=detail)
        if full := self._full(task.project):
            return PlannedTask(task=task, hold=Hold.CAP, detail=full)
        self.capacity[pool] -= 1
        self.active[task.project] = self.active.get(task.project, 0) + 1
        return PlannedTask(task=task)


def _offer_next(tasks: deque[ReadyTask], slots: _Slots, planned: list[PlannedTask]) -> None:
    """One project's turn: list its held tasks up to its next candidate, and give that one a slot if one is free."""
    while tasks:
        task = tasks.popleft()
        if task.hold is None:
            planned.append(slots.take(task))
            return
        planned.append(PlannedTask(task=task, hold=task.hold, detail=_held_detail(task)))


def plan(ready: ReadyTasks) -> list[PlannedTask]:
    """Every candidate in start order with the reason it waits, if any: `queue`'s tasks."""
    return queue(ready)[1]


def queue(ready: ReadyTasks) -> tuple[list[PlannedRequest], list[PlannedTask]]:
    """
    Return the next starts in order: the runs asking for a slot, oldest first, then every candidate in start order.

    A run asking for a slot takes its pool's next free one under the cap before any new task. Each project's tasks are
    ordered on their own by effective priority, then id. The projects take turns, the one with
    the fewest active runs first (then by name), each offering its next task; a project fills only its own runner pool's
    slots, and within the free slots its connected runners advertise (RUNNERS),
    none while the pool is paused (POOL_PAUSED).
    """
    slots = _Slots(ready)
    requests = [slots.grant(r) for r in sorted(ready.requests, key=lambda r: (r.asked_at, r.run_id))]
    queues: dict[str, deque[ReadyTask]] = {}
    for task in sorted(ready.tasks, key=lambda t: (t.project, start_order(t))):
        queues.setdefault(task.project, deque()).append(task)
    planned: list[PlannedTask] = []
    while queues:
        project = min(queues, key=lambda p: (slots.active.get(p, 0), p))
        _offer_next(queues[project], slots, planned)
        if not queues[project]:
            del queues[project]
    return requests, planned
