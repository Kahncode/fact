"""
The order of a scheduler's next starts, and why each waits: `queue`, what `fact scheduler status` shows.

It is pure and deterministic. The runs asking for a slot come first, oldest first, then every candidate in start order,
with the background run a kept start goes to (`BackgroundTurn.kept_before`) before the task it goes ahead of.
Each project's candidates are ordered on their own (`start_order`: priority, a due scheduled task first, then id); the projects take
turns, the one with the fewest active runs first (then by name), each offering its next task to its own pools: the
pool `fact.core.pool_choice` picks, as `start_next` does, or why none takes it.
"""

from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import NamedTuple

from fact.core.harness_needs import Needs
from fact.core.holds import HIDDEN_BLOCKER, NEEDS_HUMAN, RELEASE_HINT
from fact.core.pool_choice import PoolPick, given, pick, pick_for, usable
from fact.core.scheduler import (
    Hold,
    PlannedBackground,
    PlannedRequest,
    PlannedTask,
    PoolLoad,
    ReadyTask,
    ReadyTasks,
    SlotRequest,
)
from fact.core.types import PRIORITIES


def start_order(task: ReadyTask) -> tuple[int, bool, int, str]:
    """Priority, then a due scheduled task, then the issue number (another internal task after every issue), then id."""
    number = int(task.task_id) if task.task_id.isdigit() else 1 << 30
    return PRIORITIES.index(task.priority), not task.due, number, task.task_id


FACTORY_HELD = "held by a factory problem: see Home"  # the Refusals card, on Home, says what and who fixes it

_HELD_DETAIL: dict[Hold, Callable[[ReadyTask], str]] = {
    Hold.PAUSED: lambda t: (
        f"project {t.project} is paused: resume it, or start the task with Run now on the project's Tasks page"
    ),
    Hold.BUDGET: lambda t: f"project {t.project} spent the daily budget: held until 00:00 UTC, or an admin lifts it",
    Hold.INCOMPATIBLE: lambda t: t.incompatible,
    Hold.FACTORY: lambda _: FACTORY_HELD,
    Hold.NEEDS_HUMAN: lambda _: f"carries `{NEEDS_HUMAN}`: {RELEASE_HINT}",
    Hold.PARENT: lambda t: f"waits for its ancestor {t.gated_by} to be marked ready",
    Hold.DEPENDENCY: lambda t: (
        "waits on " + ", ".join([*t.waiting_on, *([HIDDEN_BLOCKER] if t.waits_on_hidden else [])])
    ),
    Hold.CHAT_OPEN: lambda _: (
        "a chat is open on it: settle or discard the chat, or start it with Run now on the project's Tasks page"
    ),
    Hold.FAILURE_CAP: lambda t: (
        f"{t.failed_runs} failed runs in a row: start it with Run now on the project's Tasks page"
    ),
}


def hold_detail(task: ReadyTask, hold: Hold | None) -> str:
    """Say why `hold` holds the task, and how to release it; "" for none."""
    detail = _HELD_DETAIL.get(hold) if hold else None
    return detail(task) if detail else ""


def route_wait(called_at: datetime) -> str:
    """Say that the task waits for the answer of the `route` call made at `called_at`."""
    return f"waiting for the route answer, since {called_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


class _Slots:
    """Each project's pools as `queue` gives their slots out, and each project's active runs."""

    def __init__(self, ready: ReadyTasks) -> None:
        self.active = {p.project: p.active for p in ready.projects}
        self.pools: dict[str, list[PoolLoad]] = defaultdict(list)
        for pool in ready.pools:
            self.pools[pool.project].append(pool)
        self.turns = dict(ready.turns)

    def _give(self, project: str, picked: PoolPick) -> str | None:
        """Take a slot of the picked pool; return its key, or None when none was picked."""
        if picked.pool is None:
            return None
        self.pools[project] = given(self.pools[project], picked.pool.pool)
        return picked.pool.pool

    def grant(self, request: SlotRequest) -> PlannedRequest:
        """Give a run asking for a slot one in the pool that takes it."""
        picked = pick_for(request, self.pools.get(request.project, []))
        pool = self._give(request.project, picked)
        if pool is None and request.kept_pool is None and (turn := self.turns.get(request.project)) is not None:
            self.turns[request.project] = turn.model_copy(update={"asking": True})
        return PlannedRequest(request=request, hold=picked.hold, detail=picked.detail, pool=pool)

    def _start(self, project: str, needs: Needs, kept: str | None = None) -> tuple[PoolPick, str | None]:
        """Give a new run a slot in the pool that takes it, the one it is `kept` to; return the pick and its key."""
        picked = pick(usable(self.pools.get(project, []), built_in=False, kept=kept), needs=needs, kept=kept)
        pool = self._give(project, picked)
        if pool is not None:
            self.active[project] = self.active.get(project, 0) + 1
        return picked, pool

    def kept(self, task: ReadyTask) -> PlannedBackground | None:
        """Give the start before `task` to the project's background run, when it is kept for it."""
        turn = self.turns.get(task.project)
        if turn is None or turn.run is None or not turn.kept_before(task):
            return None
        del self.turns[task.project]  # one at a time: none other goes before a task while it goes
        picked, pool = self._start(task.project, turn.run.needs, turn.run.kept_pool)
        return PlannedBackground(
            project=task.project, run=turn.run, before=task.task_key, hold=picked.hold, detail=picked.detail, pool=pool
        )

    def take(self, task: ReadyTask) -> PlannedTask:
        """Give a new task a slot in the pool that takes it."""
        picked, pool = self._start(task.project, task.needs)
        if (turn := self.turns.get(task.project)) is not None:
            self.turns[task.project] = turn.after(task)
        detail = picked.detail
        if picked.hold is None and task.route_called_at is not None:
            detail = route_wait(task.route_called_at)
        return PlannedTask(task=task, hold=picked.hold, detail=detail, pool=pool)


class Queue(NamedTuple):
    """The next starts, each list in order; a background run says which task it goes before."""

    requests: list[PlannedRequest]
    tasks: list[PlannedTask]
    background: list[PlannedBackground]


def _offer_next(tasks: deque[ReadyTask], slots: _Slots, planned: Queue) -> None:
    """One project's turn: list its held tasks up to its next candidate, and give one start, kept or the candidate's."""
    while tasks:
        task = tasks[0]
        if task.hold is None and (background := slots.kept(task)) is not None:
            planned.background.append(background)
            return
        tasks.popleft()
        if task.hold is None:
            planned.tasks.append(slots.take(task))
            return
        planned.tasks.append(PlannedTask(task=task, hold=task.hold, detail=hold_detail(task, task.hold)))


def queue(ready: ReadyTasks) -> Queue:
    """Return the next starts: the runs asking for a slot, oldest first, then every candidate in start order."""
    slots = _Slots(ready)
    requests = [slots.grant(r) for r in sorted(ready.requests, key=lambda r: (r.asked_at, r.run_id))]
    queues: dict[str, deque[ReadyTask]] = {}
    for task in sorted(ready.tasks, key=lambda t: (t.project, start_order(t))):
        queues.setdefault(task.project, deque()).append(task)
    planned = Queue(requests, [], [])
    while queues:
        project = min(queues, key=lambda p: (slots.active.get(p, 0), p))
        _offer_next(queues[project], slots, planned)
        if not queues[project]:
            del queues[project]
    return planned
