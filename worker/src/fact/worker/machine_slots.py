"""
A machine's slots, shared fairly by the pools its runner serves (`docs/spec/runner-pools.md`, A machine's slots).

A runner holds at most `size` workspaces at once, whatever pools they are of (`runner.slots`). Each pool keeps its own
record of those it holds (`slots.Slots`), and this decides which pool's queue is polled next.

A poll holds no slot: it may wait a minute on a pool with no work, and would keep a slot from a pool that has some. So
while a slot is free every pool's queue is polled, one poll at a time for each worker, and the order decides who
gets a slot that frees up: the pool with the fewest workspaces here first, then the one given a slot longest ago. A
pool polls once each fairer one has had a poll out for `HEAD_START_S`. Temporal answers a poll at once when its queue
has a task, so a fairer pool with work has taken the slot by then, and one without has only cost that moment.

A task a poll got counts as a slot taken until its run claims it (`starting`). Two pools' polls may still be answered
at the same moment for one slot: the second claim is refused, retryably (`slots.SLOTS_FULL`), and the task goes back
to its queue.
"""

import time
import weakref
from collections.abc import Callable
from typing import TYPE_CHECKING

from temporalio.worker import SlotPermit

if TYPE_CHECKING:
    from fact.worker.slots import Slots

HEAD_START_S = 1.0  # how long a pool's poll is out before a less fair pool polls for the same slot
RECONCILE_S = 30.0  # how often, while full, the runner asks Temporal which held runs are closed
RECONCILE_OPEN_S = 3600.0  # and while a slot is free: a run kept as held keeps its sandbox (`fact.cli.kept_sandboxes`)


class Poll(SlotPermit):
    """One poll of a pool's queue, from before it is sent until the task it got ends."""

    def __init__(self, sent_at: float) -> None:
        self.sent_at = sent_at
        self.got_task = False
        self.claimed = False  # its task's run holds a slot by now


class Gate:
    """The polls of one worker on its pool's queue: at most one waits for a task at a time."""

    def __init__(self) -> None:
        self.asking = 0  # pollers waiting for their turn
        # a permit Temporal forgets (rare, at a worker's shutdown) is garbage collected and gone from it
        self.polls: weakref.WeakSet[Poll] = weakref.WeakSet()

    def waiting_poll(self) -> Poll | None:
        """Return the poll out that no task answered yet."""
        return next((p for p in self.polls if not p.got_task), None)

    def starting(self) -> int:
        """Return how many tasks its polls got whose run has not claimed its slot yet."""
        return sum(p.got_task and not p.claimed for p in self.polls)

    def has_turn(self, now: float) -> bool:
        """Whether a less fair pool waits for this worker: it is about to poll, or only just did."""
        poll = self.waiting_poll()
        if poll is None:
            return self.asking > 0
        return now - poll.sent_at < HEAD_START_S


class MachineSlots:
    """How many workspaces this runner holds at once, and the pools sharing them."""

    def __init__(self, size: int, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.size, self.clock = size, clock
        self.pools: list[Slots] = []  # every pool served since the start: one left still holds its runs' slots
        self._reconciled = float("-inf")

    def held(self) -> int:
        return sum(len(p.held) for p in self.pools)

    def open_slots(self) -> int:
        """Return the slots no workspace holds: what the runner advertises (`fact.worker.capacity`)."""
        return max(self.size - self.held(), 0)

    def free(self) -> int:
        """Return the slots neither held by a workspace nor about to be, by a task a poll just got."""
        return max(self.size - self.held() - sum(p.starting() for p in self.pools), 0)

    def may_poll(self, pool: Slots, gate: Gate) -> bool:
        """Whether a worker of `pool` polls now: a slot is free, it has no poll out, and no fairer pool goes first."""
        if pool.on_hold() or self.free() == 0 or gate.waiting_poll() is not None:
            return False
        now, turn = self.clock(), pool.turn()
        return not any(other.turn() < turn and other.has_turn(now) for other in self.pools if other is not pool)

    async def reconcile_when_due(self) -> None:
        """Free the slots of the runs whose workflow is closed: every `RECONCILE_S` while full, else `RECONCILE_OPEN_S`."""
        every = RECONCILE_S if self.held() >= self.size else RECONCILE_OPEN_S
        if self.clock() < self._reconciled + every:
            return
        self._reconciled = self.clock()
        for pool in self.pools:
            await pool.reconcile()
