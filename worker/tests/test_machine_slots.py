"""One machine's slots shared by its pools: none idle while a pool has work, the next free one to the fewest runs."""

from pathlib import Path

import pytest
from fact.worker.machine_slots import HEAD_START_S, Gate, MachineSlots, Poll
from fact.worker.slots import Slots, SlotsFullError


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class PoolWorker:
    """A pool with one worker whose pollers always ask for a slot, as Temporal's do."""

    def __init__(self, name: str, machine: MachineSlots, folder: Path) -> None:
        self.slots, self.gate = Slots(name, machine, folder / f"{name}.json"), Gate()
        self.gate.asking = 1
        self.slots.gates.append(self.gate)
        self.runs, self.sent = 0, list[Poll]()

    def polls(self) -> bool:
        """Send a poll if it is the pool's turn; whether it did."""
        poll = self.slots.try_reserve(self.gate)
        self.sent += [] if poll is None else [poll]  # Temporal keeps the permit until its task ends
        return poll is not None

    def takes_a_task(self) -> str:
        """Its poll is answered with a task, whose run claims its slot."""
        poll = self.gate.waiting_poll()
        assert poll is not None
        poll.got_task = True
        self.runs += 1
        run = f"{self.slots.pool}-{self.runs}"
        self.slots.claim(run, run)
        return run


@pytest.fixture
def clock() -> Clock:
    return Clock()


def test_one_busy_pool_uses_every_slot_while_the_other_is_idle(tmp_path: Path, clock: Clock) -> None:
    machine = MachineSlots(3, clock=clock)
    idle, busy = PoolWorker("acme", machine, tmp_path), PoolWorker("beta", machine, tmp_path)
    assert idle.polls()  # no work for it: its poll stays out
    clock.now += HEAD_START_S

    for _ in range(3):
        assert busy.polls()  # an idle pool's poll holds no slot
        busy.takes_a_task()

    assert (machine.open_slots(), busy.polls()) == (0, False)  # full: no poll at all
    assert len(busy.slots.held) == 3  # noqa: PLR2004 - every one


def test_the_next_free_slot_goes_to_the_pool_with_the_fewest_runs(tmp_path: Path, clock: Clock) -> None:
    machine = MachineSlots(4, clock=clock)
    acme, beta = PoolWorker("acme", machine, tmp_path), PoolWorker("beta", machine, tmp_path)
    runs = []
    beta.gate.asking = 0  # beta has no work yet
    for _ in range(4):
        assert acme.polls()
        runs.append(acme.takes_a_task())
    beta.gate.asking = 1

    for n in (1, 2):  # both have work from now on: beta catches up to half
        acme.slots.release(runs.pop())
        assert not acme.polls()  # beta goes first
        assert beta.polls()
        beta.takes_a_task()
        assert len(beta.slots.held) == n
    beta.slots.release("beta-1")
    assert not acme.polls()
    assert beta.polls()


def test_pools_with_as_many_runs_take_turns(tmp_path: Path, clock: Clock) -> None:
    machine = MachineSlots(1, clock=clock)
    acme, beta = PoolWorker("acme", machine, tmp_path), PoolWorker("beta", machine, tmp_path)
    order = []
    for _ in range(4):
        taker = next(p for p in (acme, beta) if p.polls())
        order.append(taker.slots.pool)
        clock.now += 60
        taker.slots.release(taker.takes_a_task())
        taker.gate.polls.clear()
    assert order == ["acme", "beta", "acme", "beta"]


def test_a_pool_on_hold_delays_no_other(tmp_path: Path, clock: Clock) -> None:
    machine = MachineSlots(1, clock=clock)
    held, beta = PoolWorker("acme", machine, tmp_path), PoolWorker("beta", machine, tmp_path)
    held.slots.on_hold = lambda: True
    assert (held.polls(), beta.polls()) == (False, True)


def test_two_tasks_answered_at_once_for_the_last_slot_leave_one_refused(tmp_path: Path, clock: Clock) -> None:
    machine = MachineSlots(1, clock=clock)
    acme, beta = PoolWorker("acme", machine, tmp_path), PoolWorker("beta", machine, tmp_path)
    assert acme.polls()
    clock.now += HEAD_START_S
    assert beta.polls()
    acme.takes_a_task()
    with pytest.raises(SlotsFullError):
        beta.takes_a_task()
    assert machine.held() == 1


def test_fewer_slots_stop_no_run_and_take_none_until_under_the_new_size(tmp_path: Path, clock: Clock) -> None:
    machine = MachineSlots(2, clock=clock)
    acme = PoolWorker("acme", machine, tmp_path)
    runs = []
    for _ in range(2):
        assert acme.polls()
        runs.append(acme.takes_a_task())
    machine.size = 1
    acme.slots.release(runs[0])
    assert (machine.open_slots(), acme.polls()) == (0, False)
    acme.slots.release(runs[1])
    assert acme.polls()
