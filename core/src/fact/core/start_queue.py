"""
The order of a scheduler's next starts, and why each waits: `queue`, what `fact scheduler status` shows.

It is pure and deterministic. The runs asking for a slot come first, oldest first, then every candidate in start order.
Each project's candidates are ordered on their own (`start_order`: effective priority, then id); the projects take
turns, the one with the fewest active runs first (then by name), each offering its next task to its own pools: the
pool `fact.core.pool_choice` picks, as `start_next` does, or why none takes it.
"""

from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime

from fact.core.holds import NEEDS_HUMAN, RELEASE_HINT
from fact.core.pool_choice import PoolPick, given, pick, pick_for
from fact.core.scheduler import (
    Hold,
    PlannedRequest,
    PlannedTask,
    PoolLoad,
    ReadyTask,
    ReadyTasks,
    SlotRequest,
)
from fact.core.types import PRIORITIES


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


def route_wait(called_at: datetime) -> str:
    """Say that the task waits for the answer of the `route` call made at `called_at`."""
    return f"waiting for its route answer, since {called_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


class _Slots:
    """Each project's pools as `queue` gives their slots out, and each project's active runs."""

    def __init__(self, ready: ReadyTasks) -> None:
        self.active = {p.project: p.active for p in ready.projects}
        self.pools: dict[str, list[PoolLoad]] = defaultdict(list)
        for pool in ready.pools:
            self.pools[pool.project].append(pool)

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
        return PlannedRequest(request=request, hold=picked.hold, detail=picked.detail, pool=pool)

    def take(self, task: ReadyTask) -> PlannedTask:
        """Give a new task a slot in the pool that takes it."""
        picked = pick(self.pools.get(task.project, []))
        pool = self._give(task.project, picked)
        if pool is not None:
            self.active[task.project] = self.active.get(task.project, 0) + 1
        detail = picked.detail
        if picked.hold is None and task.route_called_at is not None:
            detail = route_wait(task.route_called_at)
        return PlannedTask(task=task, hold=picked.hold, detail=detail, pool=pool)


def _offer_next(tasks: deque[ReadyTask], slots: _Slots, planned: list[PlannedTask]) -> None:
    """One project's turn: list its held tasks up to its next candidate, and give that one a slot if one is free."""
    while tasks:
        task = tasks.popleft()
        if task.hold is None:
            planned.append(slots.take(task))
            return
        planned.append(PlannedTask(task=task, hold=task.hold, detail=hold_detail(task, task.hold)))


def queue(ready: ReadyTasks) -> tuple[list[PlannedRequest], list[PlannedTask]]:
    """Return the next starts in order: the runs asking for a slot, oldest first, then every candidate in start order."""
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
