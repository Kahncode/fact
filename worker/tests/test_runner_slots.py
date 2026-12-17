"""
Runners: a run's workspace steps stick to the machine that prepared it, and a runner holds at most its slots.

Each machine is a runner built by hand in the shape `version_workers` gives one (that wiring has its own test in
`test_activity_workers.py`): `prepare_workspace` on the pool's queue behind the real slot gate (`pool_tuner`), every
workspace activity on its machine's queue, `prepare_workspace` again on the pool's past-cap queue with no gate, the
real `WorkspaceActivities` claiming and freeing its slots.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fact.core.activity_contract import (
    FACT_DIR_CHANGED,
    PREPARE_WORKSPACE,
    TEARDOWN_WORKSPACE,
    machine_queue,
    past_cap_queue,
    runner_queue,
)
from fact.core.git_inputs import FactDirChangedInput
from fact.core.types import WorkspaceHandle, WorkspaceSpec
from fact.sdk.activities import call_activity
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.activity_workers import pool_tuner
from fact.worker.machine_slots import MachineSlots
from fact.worker.slots import Slots
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity, workflow
from temporalio.client import Client, WorkflowExecutionStatus, WorkflowHandle
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.runtime import Runtime, TelemetryConfig
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

POOL = "test"
QUEUE = "wf-runner-test"
STEPS = 3  # workspace steps each run takes after its prepare
AT = "-at-"  # a run id ending so, then a pool, runs on that pool rather than `POOL`
LIGHT = "light-"  # a run id starting so prepares a light workspace


@workflow.defn(name="sticky_run")
class StickyRun:
    """Prepare, wait for `go`, run a few workspace steps, tear down: the shape of every run's workspace."""

    def __init__(self) -> None:
        self.prepared = False
        self.going = False

    @workflow.run
    async def run(self, run_id: str) -> None:
        light = run_id.startswith(LIGHT)  # a light workspace, which a person waits on
        spec = WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#1", repos=[], light=light)
        pool = run_id.partition(AT)[2] or POOL
        handle = await call_activity(PREPARE_WORKSPACE, spec, WorkspaceHandle, handle=None, pool=pool)
        self.prepared = True
        await workflow.wait_condition(lambda: self.going)
        for _ in range(STEPS):
            await call_activity(FACT_DIR_CHANGED, FactDirChangedInput(handle=handle, repo="a/b"), bool, handle=handle)
        await call_activity(TEARDOWN_WORKSPACE, handle, type(None), handle=handle)

    @workflow.signal
    def go(self) -> None:
        self.going = True

    @workflow.query
    def is_prepared(self) -> bool:
        return self.prepared


class _Step:
    def log(self, *_: object) -> None:
        pass

    def finish(self, *_: object, **__: object) -> None:
        pass


class _Reporter:
    @asynccontextmanager
    async def step(self, *_: object, **__: object) -> AsyncIterator[_Step]:
        yield _Step()


@dataclass
class Machine:
    """One runner machine: a runner whose handles name its queue, and what ran on it, in order."""

    name: str
    events: list[tuple[str, str]]  # (activity, run id), shared by every machine of the test
    seen: list[tuple[str, str, str]] = field(default_factory=list)  # (machine, activity, run id)
    slots: Slots | None = None  # set once its workers run
    pool: str = POOL

    @property
    def task_queue(self) -> str:
        return machine_queue(self.pool, self.name)

    async def prepare(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        self.events.append((PREPARE_WORKSPACE, spec.run_id))
        self.seen.append((self.name, PREPARE_WORKSPACE, spec.run_id))
        return WorkspaceHandle(run_id=spec.run_id, root=f"/ws/{spec.run_id}", task_queue=self.task_queue)

    async def teardown(self, handle: WorkspaceHandle) -> None:
        self.events.append((TEARDOWN_WORKSPACE, handle.run_id))
        self.seen.append((self.name, TEARDOWN_WORKSPACE, handle.run_id))

    def workers(self, client: Client, slots: Slots) -> list[Worker]:
        activities = WorkspaceActivities(self, _Reporter(), slots=slots)  # type: ignore[arg-type]

        @activity.defn(name=FACT_DIR_CHANGED)
        async def fact_dir_changed(spec: FactDirChangedInput) -> bool:
            self.seen.append((self.name, FACT_DIR_CHANGED, spec.handle.run_id))
            return False

        on_machine = [activities.prepare_workspace, activities.teardown_workspace, fact_dir_changed]
        options: dict[str, Any] = {"identity": f"runner-{self.name}"}
        return [
            Worker(client, task_queue=self.task_queue, activities=on_machine, **options),
            Worker(
                client,
                task_queue=runner_queue(self.pool),
                activities=[activities.prepare_workspace],
                tuner=pool_tuner(slots),
                **options,
            ),
            Worker(client, task_queue=past_cap_queue(self.pool), activities=[activities.prepare_workspace], **options),
        ]


@asynccontextmanager
async def runners(
    client: Client, machines: list[Machine], tmp_path: Path, size: int = 1, *, shared: MachineSlots | None = None
) -> AsyncIterator[None]:
    """Run the machines' workers, each with `size` slots; `shared`: they are the pools of one machine instead."""
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(
            Worker(client, task_queue=QUEUE, workflows=[StickyRun], workflow_runner=UnsandboxedWorkflowRunner())
        )
        for m in machines:  # each its own process: one client polls a queue once per build id
            own = await Client.connect(
                client.service_client.config.target_host,
                data_converter=pydantic_data_converter,
                runtime=Runtime(telemetry=TelemetryConfig()),
            )
            m.slots = Slots(m.pool, shared or MachineSlots(size), tmp_path / f"{m.name}.json", [own])
            for worker in m.workers(own, m.slots):
                await stack.enter_async_context(worker)
        yield


async def _start(client: Client, run_id: str) -> WorkflowHandle:
    return await client.start_workflow(StickyRun.run, run_id, id=f"{run_id}-{uuid.uuid4().hex[:6]}", task_queue=QUEUE)


async def _until_prepared(handle: WorkflowHandle) -> None:
    async with asyncio.timeout(20):
        while not await handle.query(StickyRun.is_prepared):  # noqa: ASYNC110 - the workflow is asked, not awaited
            await asyncio.sleep(0.05)


async def _until_a_poll_waits(slots: Slots) -> None:
    """Return once the pool's worker asks for a slot it cannot get: its next poll blocks in the gate, none is out."""
    async with asyncio.timeout(20):
        while not (slots.polls_waiting and slots.polls_out == 0):  # noqa: ASYNC110 - Temporal's poller, not awaited
            await asyncio.sleep(0.01)


async def test_every_workspace_step_of_a_run_goes_to_the_machine_that_prepared_it(tmp_path: Path) -> None:
    env = await time_skipping_env()
    events: list[tuple[str, str]] = []
    a, b = Machine("a", events), Machine("b", events)
    # no timer anywhere: awaiting a result must not move the clock past a workflow task's timeout (`Task not found`)
    with env.auto_time_skipping_disabled():
        async with runners(env.client, [a, b], tmp_path):
            first = await _start(env.client, "r1")
            await _until_prepared(first)  # one machine holds its only slot: the other takes the second run
            second = await _start(env.client, "r2")
            try:
                await _until_prepared(second)
                for handle in (first, second):
                    await handle.signal(StickyRun.go)
                await asyncio.gather(first.result(), second.result())
            finally:
                for handle in (first, second):
                    await terminate_if_running(handle)

    machine_of = {run: m for m, name, run in [*a.seen, *b.seen] if name == PREPARE_WORKSPACE}
    assert sorted(machine_of.values()) == ["a", "b"]
    for m, _, run in [*a.seen, *b.seen]:
        assert m == machine_of[run]
    assert len([s for s in [*a.seen, *b.seen] if s[1] == FACT_DIR_CHANGED]) == 2 * STEPS


async def test_a_runner_with_one_slot_prepares_the_next_workspace_only_after_the_first_is_torn_down(
    tmp_path: Path,
) -> None:
    env = await time_skipping_env()
    events: list[tuple[str, str]] = []
    only = Machine("only", events)
    with env.auto_time_skipping_disabled():  # no timer anywhere: see the test above
        async with runners(env.client, [only], tmp_path, size=1):
            first = await _start(env.client, "r1")
            await _until_prepared(first)
            second = await _start(env.client, "r2")
            try:
                assert only.slots is not None
                await _until_a_poll_waits(only.slots)  # r1 holds the only slot: no poll is out to take r2's prepare
                assert events == [(PREPARE_WORKSPACE, "r1")]
                await first.signal(StickyRun.go)
                await first.result()
                await _until_prepared(second)
                await second.signal(StickyRun.go)
                await second.result()
            finally:
                for handle in (first, second):
                    await terminate_if_running(handle)

    assert events == [
        (PREPARE_WORKSPACE, "r1"),
        (TEARDOWN_WORKSPACE, "r1"),
        (PREPARE_WORKSPACE, "r2"),
        (TEARDOWN_WORKSPACE, "r2"),
    ]


async def test_a_pool_with_no_work_never_keeps_the_machines_only_slot_from_another(tmp_path: Path) -> None:
    env = await time_skipping_env()
    events: list[tuple[str, str]] = []
    idle, busy = Machine("idle", events, pool="idle"), Machine("busy", events, pool="busy")
    with env.auto_time_skipping_disabled():  # no timer anywhere: see the first test
        async with runners(env.client, [idle, busy], tmp_path, shared=MachineSlots(1)):
            for run in ("r1", "r2"):  # the idle pool's poll is out all along, for up to a minute
                handle = await _start(env.client, f"{run}{AT}busy")
                try:
                    await _until_prepared(handle)
                    await handle.signal(StickyRun.go)
                    await handle.result()
                finally:
                    await terminate_if_running(handle)
    assert {run for _, run in events} == {f"r1{AT}busy", f"r2{AT}busy"}


async def test_a_light_workspace_is_prepared_past_a_full_runners_slots(tmp_path: Path) -> None:
    env = await time_skipping_env()
    events: list[tuple[str, str]] = []
    only = Machine("only", events)
    async with runners(env.client, [only], tmp_path, size=1):
        first = await _start(env.client, "r1")
        await _until_prepared(first)
        light = await _start(env.client, f"{LIGHT}r2")
        try:
            await _until_prepared(light)  # r1 holds the only slot: a person waits on this one
            assert only.slots is not None
            assert set(only.slots.held) == {"r1", f"{LIGHT}r2"}
        finally:
            for handle in (first, light):
                await terminate_if_running(handle)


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
