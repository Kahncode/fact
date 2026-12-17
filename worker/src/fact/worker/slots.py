"""
A runner's slots: how many workspaces of one runner pool it holds at once (`project-isolation.md`, Control and runners).

A runner holds at most `size` workspaces of a pool. Its `prepare_workspace` workers on the pool's queue
(`runner-<pool>`, one per project version it serves) poll only with a slot reserved (`SlotGate`, their Temporal slot
supplier): a poll counts against the slots from before it is sent until its task ends, so no more polls are out than
slots are free, and a task polled for the last slot is the only one. `prepare_workspace` turns its reservation into the
run's slot (`Slots.claim`) before it prepares anything, and the slot is freed when the workspace is torn down
(`Slots.release`). Polls waiting for a slot are served in turn, so a version whose poll is out (until the server ends
it, about a minute, when no task comes for that version) cannot starve another. A light workspace a person waits on
(planning, onboarding) comes on the pool's past-cap queue (`past-cap-<pool>`) instead, polled without a slot: its
claim holds one past the size, so it starts and resumes while the pool is full. A claim that finds no slot (only after
a restart that forgot a reservation) fails retryably (`SLOTS_FULL`) and Temporal hands the task on.

While the runner holds the pool (`on_hold`: Docker unavailable on a `docker` pool, `docker_watch.py`) no slot is free:
the runner sends no poll, and a poll already out when the hold began finds its claim refused (`SLOTS_FULL`), so the
task goes to another runner, or back to this one once Docker answers. A light workspace's claim past the size is
refused the same way: the hold holds past the cap too. Usage never holds slots: a runner whose account reaches its
reserve pauses its pools in the factory instead (`usage_watch.py`), which holds the runs going on at their next step
that needs the runner (`fact.sdk.pool_holds`).

The workspaces held are on disk (`<data_dir>/run/slots/<generation>-<pool>.json`, run id to workflow id), so a
restarted runner still counts the runs it holds; the reservations are only polls in flight, which a restart ends. A
run that ended without a teardown (failed, or left for a person) keeps its files but not its slot: while every slot
is held, the runner asks Temporal every `RECONCILE_S` which held runs are closed and frees theirs.
"""

import asyncio
import itertools
import json
import time
import weakref
from collections.abc import Callable, Sequence
from pathlib import Path

from fact.core.logging import get_logger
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
RECONCILE_S = 30.0  # how often, while full, the runner asks Temporal which held runs are closed
SLOTS_FULL = "RunnerSlotsFull"  # the error type of a `prepare_workspace` that found no free slot: retried


class SlotsFullError(RuntimeError):
    """Every slot is held: the run's workspace is prepared elsewhere, or here once one is freed."""


class Slots:
    """The workspaces this runner holds on one pool, at most `size`, recorded at `path`."""

    def __init__(  # noqa: PLR0913 - what a runner's slots on one pool are made of
        self,
        pool: str,
        size: int,
        path: Path,
        clients: Sequence[Client] = (),
        *,
        clock: Callable[[], float] = time.monotonic,
        on_hold: Callable[[], bool] = lambda: False,
    ) -> None:
        self.pool, self.size, self._path, self._clock = pool, size, path, clock
        self._clients = tuple(clients)  # the namespaces its runs live in: its project's, then the factory's (AI edit)
        self.on_hold = on_hold  # whether the runner holds the pool (Docker unavailable): it takes no new run
        self._next_reconcile = 0.0
        self.held: dict[str, str] = self._read()  # run id -> workflow id
        # polls out: a permit Temporal forgets (rare, at a worker's shutdown) is garbage collected and gone from it
        self._reserved: weakref.WeakSet[SlotPermit] = weakref.WeakSet()
        self._tickets = itertools.count()
        self._waiting: set[int] = set()  # the turns of the polls waiting for a slot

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
        """Return how many polls wait in `reserve` for a slot."""
        return len(self._waiting)

    @property
    def polls_out(self) -> int:
        """Return how many polls hold a reservation: sent, or running the task they got."""
        return len(self._reserved)

    def open_slots(self) -> int:
        """Return the slots no workspace holds: what the runner advertises (`fact.worker.capacity`)."""
        return max(self.size - len(self.held), 0)

    def free(self) -> int:
        """Return the slots neither held by a workspace nor reserved by a poll; none while the pool is on hold."""
        if self.on_hold():
            return 0
        return max(self.size - len(self.held) - len(self._reserved), 0)

    async def reserve(self) -> SlotPermit:
        """Wait for a free slot, in turn, and reserve it for one poll; while every slot is held, reconcile."""
        turn = next(self._tickets)
        self._waiting.add(turn)
        try:
            while not (self.free() and turn == min(self._waiting)):
                if len(self.held) >= self.size and self._clock() >= self._next_reconcile:
                    self._next_reconcile = self._clock() + RECONCILE_S
                    await self.reconcile()
                    continue
                await asyncio.sleep(POLL_S)
        finally:
            self._waiting.discard(turn)
        return self._permit()

    def try_reserve(self) -> SlotPermit | None:
        return self._permit() if self.free() and not self._waiting else None

    def _permit(self) -> SlotPermit:
        permit = SlotPermit()
        self._reserved.add(permit)
        return permit

    def unreserve(self, permit: SlotPermit) -> None:
        self._reserved.discard(permit)

    def claim(self, run_id: str, workflow_id: str, *, past_cap: bool = False) -> bool:
        """
        Hold a slot for `run_id`, the one its poll reserved; return whether it is new (False: the run holds one).

        Raise `SlotsFullError` when every slot is held already, or the pool is on hold. `past_cap`: a light workspace
        a person waits on (the pool's past-cap queue, polled without a reservation) holds one when every slot is held,
        but not while the pool is on hold.
        """
        if run_id in self.held:
            return False
        if self.on_hold():  # the hold holds past the cap too: `past_cap` is an exception to the size alone
            msg = f"runner holds pool {self.pool} (Docker unavailable): it takes no new run of it"
            raise SlotsFullError(msg)
        if past_cap:
            self.held[run_id] = workflow_id
            self._write()
            log.info("slot_claimed_past_cap", pool=self.pool, run_id=run_id, held=len(self.held), size=self.size)
            return True
        if len(self.held) >= self.size:
            msg = f"runner holds {self.size} workspaces of pool {self.pool} already"
            raise SlotsFullError(msg)
        self.held[run_id] = workflow_id
        self._write()
        log.info("slot_claimed", pool=self.pool, run_id=run_id, held=len(self.held), size=self.size)
        return True

    def release(self, run_id: str) -> None:
        if self.held.pop(run_id, None) is None:
            return
        self._write()
        log.info("slot_released", pool=self.pool, run_id=run_id, held=len(self.held), size=self.size)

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
    """The activity slot supplier of a pool queue's worker: each poll holds a slot reservation until its task ends."""

    def __init__(self, slots: Slots) -> None:
        self._slots = slots

    async def reserve_slot(self, ctx: SlotReserveContext) -> SlotPermit:  # noqa: ARG002 - Temporal's signature
        return await self._slots.reserve()

    def try_reserve_slot(self, ctx: SlotReserveContext) -> SlotPermit | None:  # noqa: ARG002
        return self._slots.try_reserve()

    def mark_slot_used(self, ctx: SlotMarkUsedContext) -> None:
        """Claim nothing: `prepare_workspace` claims the slot itself, as it knows the run."""

    def release_slot(self, ctx: SlotReleaseContext) -> None:
        if ctx.permit is not None:
            self._slots.unreserve(ctx.permit)
