"""A restarted runner still counts the workspaces it holds, and frees the slots of runs that closed without a teardown."""

from pathlib import Path
from typing import Any

from fact.worker.machine_slots import RECONCILE_OPEN_S, RECONCILE_S, MachineSlots
from fact.worker.slots import Slots
from temporalio.client import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode

POOL = "test"


class _Described:
    def __init__(self, status: WorkflowExecutionStatus) -> None:
        self.status = status


class _Temporal:
    """Stands in for the client `Slots.reconcile` describes the held runs' workflows with."""

    def __init__(self, statuses: dict[str, WorkflowExecutionStatus]) -> None:
        self._statuses = statuses

    def get_workflow_handle(self, workflow_id: str) -> Any:  # noqa: ANN401 - a stand-in handle
        status = self._statuses.get(workflow_id)

        class _Handle:
            async def describe(self) -> _Described:
                if status is None:  # not in this namespace
                    msg = "workflow not found"
                    raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")
                return _Described(status)

        return _Handle()


async def test_a_restarted_runner_still_holds_its_workspaces_until_their_runs_close(tmp_path: Path) -> None:
    path = tmp_path / "slots.json"
    Slots(POOL, MachineSlots(2), path).claim("r1", "wf-1")
    Slots(POOL, MachineSlots(2), path).claim("r2", "wf-2")
    temporal = _Temporal({"wf-1": WorkflowExecutionStatus.FAILED, "wf-2": WorkflowExecutionStatus.RUNNING})

    restarted = Slots(POOL, MachineSlots(2), path, [temporal])  # type: ignore[list-item]
    assert restarted.free() == 0
    await restarted.reconcile()  # r1 failed without a teardown: its files stay, its slot goes

    assert restarted.held == {"r2": "wf-2"}
    assert Slots(POOL, MachineSlots(2), path).free() == 1


async def test_a_held_run_is_looked_for_in_each_namespace_its_pools_runs_live_in(tmp_path: Path) -> None:
    path = tmp_path / "slots.json"
    for run_id, workflow_id in [("edit", "wf-edit"), ("gone", "wf-gone"), ("own", "wf-own")]:
        Slots(POOL, MachineSlots(3), path).claim(run_id, workflow_id)
    project = _Temporal({"wf-own": WorkflowExecutionStatus.RUNNING})
    factory = _Temporal({"wf-edit": WorkflowExecutionStatus.RUNNING})  # an AI edit on the pool: the factory's

    restarted = Slots(POOL, MachineSlots(3), path, [project, factory])  # type: ignore[list-item]
    await restarted.reconcile()

    assert restarted.held == {"edit": "wf-edit", "own": "wf-own"}  # only the one no namespace has is freed


async def test_a_closed_run_s_slot_is_freed_within_the_hour_while_others_are_free_and_at_once_when_full(
    tmp_path: Path,
) -> None:
    """A failed run named as held keeps its sandbox: the runner's cleanup reads the slots files."""
    now = [0.0]
    machine = MachineSlots(2, clock=lambda: now[0])
    closed = _Temporal({"wf-1": WorkflowExecutionStatus.FAILED, "wf-2": WorkflowExecutionStatus.FAILED})
    slots = Slots(POOL, machine, tmp_path / "slots.json", [closed])  # type: ignore[list-item]
    await machine.reconcile_when_due()
    slots.claim("r1", "wf-1")

    now[0] = RECONCILE_S
    await machine.reconcile_when_due()
    assert set(slots.held) == {"r1"}  # a slot is free: no hurry
    now[0] = RECONCILE_OPEN_S
    await machine.reconcile_when_due()
    assert slots.held == {}

    slots.claim("r1", "wf-1")
    slots.claim("r2", "wf-2")
    now[0] += RECONCILE_S
    await machine.reconcile_when_due()
    assert slots.held == {}
