"""
A pool's share of its runner's slots: the workspaces this runner holds of it (`docs/spec/project-isolation.md`).

The machine's number of slots and who gets the next free one are `machine_slots.MachineSlots`', which every pool of the
runner shares. Its `prepare_workspace` workers on the pool's queue (`runner-<pool>`, one per project version it serves)
poll only when it says so (`SlotGate`, their Temporal slot supplier): never while every slot is held.
`prepare_workspace` claims the run's slot (`Slots.claim`) before it prepares anything, and the slot is freed when the
workspace is torn down (`Slots.release`). A light workspace a person waits on (planning, onboarding) comes on the
pool's past-cap queue (`past-cap-<pool>`) instead, polled whatever the slots: its claim holds one past the size, so it
starts and resumes while the machine is full. A claim that finds no slot (another pool's task came at the same moment)
fails retryably (`SLOTS_FULL`) and Temporal hands the task on.

While the runner holds the pool (`on_hold`: Docker unavailable on a `docker` pool, `docker_watch.py`) it sends no poll
for it, and a poll already out when the hold began finds its claim refused (`SLOTS_FULL`), so the
task goes to another runner, or back to this one once Docker answers. A light workspace's claim past the size is
refused the same way: the hold holds past the cap too. Usage never holds slots: a runner whose account reaches its
reserve pauses its pools in the factory instead (`usage_watch.py`), which holds the runs going on at their next step
that needs the runner (`fact.sdk.pool_holds`).

The workspaces held are on disk (`<data_dir>/run/slots/<generation>-<pool>.json`, run id to workflow id), so a
restarted runner still counts the runs it holds; the polls are only calls in flight, which a restart ends. A
run that ended without a teardown (failed, or left for a person) keeps its files but not its slot: the runner asks
Temporal which held runs are closed and frees theirs, every `RECONCILE_S` while every slot is held, else every
`RECONCILE_OPEN_S`.
"""

import asyncio
import json
from collections.abc import Callable, Sequence
from pathlib import Path

from fact.core.logging import get_logger
from fact.worker.machine_slots import Gate, MachineSlots, Poll
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import (
    CustomSlotSupplier,
    SlotMarkUsedContext,
    SlotPermit,
    SlotReleaseContext,
    SlotReserveContext,
)

log = get_logger(__name__)

POLL_S = 0.2  # how often a poll waiting for a slot looks again
SLOTS_FULL = "RunnerSlotsFull"  # the error type of a `prepare_workspace` that found no free slot: retried


class SlotsFullError(RuntimeError):
    """Every slot is held: the run's workspace is prepared elsewhere, or here once one is freed."""


class Slots:
    """The workspaces this runner holds of one pool, recorded at `path`, within its machine's slots."""

    def __init__(
        self,
        pool: str,
        machine: MachineSlots,
        path: Path,
        clients: Sequence[Client] = (),
        *,
        on_hold: Callable[[], bool] = lambda: False,
    ) -> None:
        self.pool, self.machine, self._path = pool, machine, path
        self._clients = tuple(clients)  # the namespaces its runs live in: its project's
        self.on_hold = on_hold  # whether the runner holds the pool (Docker unavailable): it takes no new run
        self.held: dict[str, str] = self._read()  # run id -> workflow id
        self.gates: list[Gate] = []  # one per worker of its queue
        self._last_given = 0.0  # when it last got a slot
        machine.pools.append(self)

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            log.warning("slots_unreadable", path=str(self._path), error=str(exc))
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def _write(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.held, sort_keys=True), encoding="utf-8")
        tmp.replace(self._path)

    @property
    def polls_waiting(self) -> int:
        """Return how many polls wait in `reserve` for their turn."""
        return sum(g.asking for g in self.gates)

    @property
    def polls_out(self) -> int:
        """Return how many polls are sent, or running the task they got."""
        return sum(len(g.polls) for g in self.gates)

    def starting(self) -> int:
        """Return how many tasks its polls got whose run has not claimed its slot yet."""
        return sum(g.starting() for g in self.gates)

    def turn(self) -> tuple[int, float, str]:
        """Return its place in the order the machine's pools get a free slot: the lowest first."""
        return len(self.held) + self.starting(), self._last_given, self.pool

    def has_turn(self, now: float) -> bool:
        """Whether a less fair pool waits for this one to poll first."""
        return not self.on_hold() and any(g.has_turn(now) for g in self.gates)

    def open_slots(self) -> int:
        """Return the machine's slots no workspace holds, of any pool."""
        return self.machine.open_slots()

    def free(self) -> int:
        """Return the slots it may take now: the machine's free ones, none while the pool is on hold."""
        return 0 if self.on_hold() else self.machine.free()

    async def reserve(self, gate: Gate) -> Poll:
        """Wait for the worker's turn to poll the pool's queue; meanwhile, free the slots of closed runs."""
        gate.asking += 1
        try:
            while not self.machine.may_poll(self, gate):
                await self.machine.reconcile_when_due()
                await asyncio.sleep(POLL_S)
        finally:
            gate.asking -= 1
        return self._poll(gate)

    def try_reserve(self, gate: Gate) -> Poll | None:
        return self._poll(gate) if self.machine.may_poll(self, gate) else None

    def _poll(self, gate: Gate) -> Poll:
        poll = Poll(self.machine.clock())
        gate.polls.add(poll)
        return poll

    def claim(self, run_id: str, workflow_id: str, *, past_cap: bool = False) -> bool:
        """
        Hold a slot for `run_id`; return whether it is new (False: the run holds one).

        Raise `SlotsFullError` when every slot of the machine is held already, or the pool is on hold. `past_cap`: a
        light workspace a person waits on (the pool's past-cap queue, polled whatever the slots) holds one when every
        slot is held, but not while the pool is on hold.
        """
        if run_id in self.held:
            return False
        if self.on_hold():  # the hold holds past the cap too: `past_cap` is an exception to the size alone
            msg = f"runner holds pool {self.pool} (Docker unavailable): it takes no new run of it"
            raise SlotsFullError(msg)
        size = self.machine.size
        if not past_cap and self.machine.held() >= size:
            msg = f"runner holds {size} workspaces already"
            raise SlotsFullError(msg)
        self.held[run_id] = workflow_id
        self._write()
        if not past_cap:  # the task its poll got: no longer about to take a slot, it holds one
            self._claimed_poll()
            self._last_given = self.machine.clock()
        log.info("slot_claimed", pool=self.pool, run_id=run_id, held=self.machine.held(), size=size, past_cap=past_cap)
        return True

    def _claimed_poll(self) -> None:
        for gate in self.gates:
            for poll in gate.polls:
                if poll.got_task and not poll.claimed:
                    poll.claimed = True
                    return

    def release(self, run_id: str) -> None:
        if self.held.pop(run_id, None) is None:
            return
        self._write()
        log.info("slot_released", pool=self.pool, run_id=run_id, held=self.machine.held(), size=self.machine.size)

    async def reconcile(self) -> None:
        """Free the slot of every held run whose workflow is closed (or gone); one Temporal cannot tell about stays."""
        if not self._clients:
            return
        for run_id, workflow_id in list(self.held.items()):
            if await workflow_closed(self._clients, workflow_id):
                log.info("slot_of_closed_run", pool=self.pool, run_id=run_id, workflow_id=workflow_id)
                self.release(run_id)


async def workflow_closed(clients: Sequence[Client], workflow_id: str) -> bool:
    """Whether the workflow is closed in the namespace that has it, or gone from every one of `clients`."""
    for client in clients:
        try:
            described = await client.get_workflow_handle(workflow_id).describe()
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                continue
            log.warning("slot_reconcile_failed", workflow_id=workflow_id, error=str(exc))
            return False
        return described.status != WorkflowExecutionStatus.RUNNING
    return True


class SlotGate(CustomSlotSupplier):
    """The activity slot supplier of a pool queue's worker: it polls when the machine says it is the pool's turn."""

    def __init__(self, slots: Slots) -> None:
        self._slots, self._gate = slots, Gate()
        slots.gates.append(self._gate)

    async def reserve_slot(self, ctx: SlotReserveContext) -> SlotPermit:  # noqa: ARG002 - Temporal's signature
        return await self._slots.reserve(self._gate)

    def try_reserve_slot(self, ctx: SlotReserveContext) -> SlotPermit | None:  # noqa: ARG002
        return self._slots.try_reserve(self._gate)

    def mark_slot_used(self, ctx: SlotMarkUsedContext) -> None:
        """Count the task as about to take a slot: `prepare_workspace` claims it itself, as it knows the run."""
        if isinstance(ctx.permit, Poll):
            ctx.permit.got_task = True

    def release_slot(self, ctx: SlotReleaseContext) -> None:
        if isinstance(ctx.permit, Poll):
            self._gate.polls.discard(ctx.permit)
