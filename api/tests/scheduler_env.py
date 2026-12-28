"""Shared by the scheduler tests: a factory with project `acme` (its issues in `task_repo`), `beta`, and fakes."""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

from fact.api import capacity
from fact.api.mirror import store
from fact.core.capacity import SignIn
from fact.core.hooks import HookOutput
from fact.core.model_columns import utcnow
from fact.core.slot_grants import GrantedPool
from fact.core.types import RunResult
from fake_schedules import FakeSchedules
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel
from routing_env import FakeRoute, pin_of
from starlette.datastructures import State
from task_repo import PROJECT, PROJECT_YAML, write
from temporalio.api.history.v1 import HistoryEvent
from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError
from temporalio.service import RPCError

BETA = "beta"
FIRED = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
POOL = f"{PROJECT}/local"  # acme's one pool
BETA_POOL = f"{BETA}/local"


BETA_YAML = PROJECT_YAML.replace("name: acme", f"name: {BETA}").split("task_source:")[0] + "pools: [{name: local}]\n"
LOCAL_POOL = "pools: [{name: local}]\n"  # what `task_repo` declares
SCHEDULE = "title: {name}\ncron: '0 3 * * *'\nworkflow: maintenance\nprompt: {name}\n"


def with_pool(text: str, cap: int | None) -> str:
    """Return a `project.yaml` with its `local` pool capped at `cap`, or stating no cap (None)."""
    return text if cap is None else with_pools(text, f"{{name: local, max_concurrent_runs: {cap}}}")


def with_pools(text: str, *pools: str) -> str:
    """Return a `project.yaml` declaring `pools`, a YAML mapping each, in place of its one `local` pool."""
    return text.replace(LOCAL_POOL, f"pools: [{', '.join(pools)}]\n")


def declare_pools(checkout: Path, *pools: str) -> None:
    """Declare `pools` in the `.fact/project.yaml` of `checkout`, before `write_config` caps its one `local` pool."""
    project = checkout / ".fact" / "project.yaml"
    project.write_text(with_pools(project.read_text(encoding="utf-8"), *pools), encoding="utf-8")


def own_pool(checkout: Path, cap: int | None) -> None:
    """Give the project of `checkout` its own `local` pool capped at `cap`, in its `.fact/project.yaml`."""
    project = checkout / ".fact" / "project.yaml"
    project.write_text(with_pool(project.read_text(encoding="utf-8"), cap), encoding="utf-8")


def write_config(tmp_path: Path, checkout: Path, *, pool_cap: int | None = 3, beta: Path | None = None) -> Path:
    """
    `acme` (its issues: #4, #5, #6 ready, #7 waiting on #6); `broken` (an invalid config) is skipped.

    `remote` has no checkout and GitHub serves no home: it offers nothing. `acme` runs on its own pool `acme/local`,
    whose `max_concurrent_runs` is `pool_cap`; with `beta` (a `beta_tasks` checkout), `beta` on its own `beta/local`,
    capped the same: the two never share slots.
    """
    broken = tmp_path / "broken"  # an invalid config: skipped, not fatal
    write(broken, {".fact/project.yaml": PROJECT_YAML.replace("repo: acme/app", "")})
    for project in (checkout, beta):
        if project is not None:
            own_pool(project, pool_cap)
    config = tmp_path / "fact.yaml"
    listed = f"  - name: {BETA}\n    home: acme/beta\n    path: {beta.as_posix()}\n" if beta else ""
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n"
        f"projects:\n  - name: {PROJECT}\n    home: acme/home\n    path: {checkout.as_posix()}\n"
        f"  - name: remote\n    home: acme/remote\n  - name: broken\n    home: acme/b\n    path: {broken.as_posix()}\n"
        + listed,
        encoding="utf-8",
    )
    return config


def beta_tasks(root: Path) -> Path:
    """Write project `beta`'s checkout: no task source, its scheduled tasks `a` and `b` (`set_due` makes them due)."""
    files = {".fact/project.yaml": BETA_YAML}
    for name in ("a", "b"):
        files[f".fact/schedules/{name}.yaml"] = SCHEDULE.format(name=name)
        files[f".fact/prompts/{name}.md"] = "Do it.\n"
    write(root, files)
    return root


async def set_due(app: FastAPI, *keys: str, due: datetime = FIRED) -> None:
    """Mark the scheduled tasks `keys` due, as a fire does."""
    async with app.state.sessions() as session:
        for key in keys:
            row = await store.find(session, key)
            assert row is not None, key
            row.due_since = due
        await session.commit()


async def add_run(
    client: AsyncClient, n: int, task_key: str, trigger: str = "manual", *, project: str = PROJECT, **update: str
) -> None:
    body = {"workflow_id": f"run-{n}", "project": project, "task_key": task_key, "workflow_type": "standard"}
    body["trigger"] = trigger
    run = (await client.post("/api/v1/run-records", json=body)).json()
    if update:
        await client.patch(f"/api/v1/runs/{run['id']}", json=update)


class FakeTemporal(FakeSchedules, FakeRoute):
    """
    `app.state.temporal` whose client records each started workflow id and each signal; `forbid` fails any use.

    Its `route` routes each start (`FakeRoute`), and `pins` records the build id each start was pinned to.
    """

    address = "test"

    def __init__(self, *, forbid: bool = False) -> None:
        super().__init__()
        self.pins: dict[str, str | None] = {}
        self.forbid = forbid
        self.started: list[str] = []
        self.inputs: dict[str, tuple[str, object]] = {}  # workflow id -> (workflow type, its input)
        self.signals: list[tuple[str, str]] = []  # (workflow id, signal name)
        self.granted: list[tuple[str, str]] = []  # (workflow id, the pool its slot was granted in)
        self.closed: dict[str, Closed] = {}  # workflow id -> how it closed; any other is open
        self.terminated: list[str] = []  # each workflow id terminated
        self.cancelled: list[str] = []  # each workflow id asked to stop
        self.errors: dict[str, RPCError] = {}  # workflow id -> what describing it raises (not found: a lost workflow)
        self.namespaces: list[str | None] = []  # the namespace each use asked for (None: the factory's)
        self.described: list[tuple[str | None, str]] = []  # (the namespace asked last, workflow id) per describe

    async def client(self, namespace: str | None = None) -> FakeTemporal:
        assert not self.forbid, "the tick touched Temporal"
        self.namespaces.append(namespace)
        return self

    @property
    def namespace(self) -> str | None:
        """The namespace of the client asked for last."""
        return self.namespaces[-1]

    async def start_workflow(
        self,
        wf_type: str,
        arg: object,
        *,
        id: str,  # noqa: A002
        task_queue: str,  # noqa: ARG002
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        self.pins[id] = pin_of(kwargs)
        self.started.append(id)
        self.inputs[id] = (wf_type, arg)

    def get_workflow_handle(self, workflow_id: str, *, result_type: type[BaseModel] | None = None) -> FakeHandle:
        return FakeHandle(self, workflow_id, result_type)

    async def list_schedules(self) -> AsyncIterator[object]:
        """No Schedule: the task sync finds nothing of its own to delete."""
        return _nothing()

    def list_workflows(self, query: str | None = None) -> AsyncIterator[object]:  # noqa: ARG002
        """No open workflow: the task sync finds no orphan."""
        return _nothing()


async def _nothing() -> AsyncIterator[object]:
    for item in ():
        yield item


class FakeHandle:
    def __init__(self, temporal: FakeTemporal, workflow_id: str, result_type: type[BaseModel] | None = None) -> None:
        self.temporal, self.workflow_id, self.result_type = temporal, workflow_id, result_type

    def fetch_history_events(self, **kwargs: object) -> AsyncIterator[HistoryEvent]:
        return self.temporal.fetch_history_events(**kwargs)

    async def signal(self, name: str, arg: object = None) -> None:
        self.temporal.signals.append((self.workflow_id, name))
        if isinstance(arg, GrantedPool):
            self.temporal.granted.append((self.workflow_id, arg.pool))

    async def describe(self) -> Closed:
        self.temporal.described.append((self.temporal.namespaces[-1], self.workflow_id))
        if (error := self.temporal.errors.get(self.workflow_id)) is not None:
            raise error
        return self.temporal.closed.get(self.workflow_id, Closed(WorkflowExecutionStatus.RUNNING, None))

    async def cancel(self, *, reason: str) -> None:  # noqa: ARG002
        self.temporal.cancelled.append(self.workflow_id)

    async def terminate(self, *, reason: str) -> None:  # noqa: ARG002
        self.temporal.terminated.append(self.workflow_id)

    async def result(
        self,
        *,
        follow_runs: bool = True,  # noqa: ARG002 - `WorkflowHandle.result`'s own parameters, and no others
        rpc_metadata: Mapping[str, str | bytes] | None = None,  # noqa: ARG002
        rpc_timeout: timedelta | None = None,  # noqa: ARG002
    ) -> BaseModel | dict[str, Any]:
        closed = self.temporal.closed[self.workflow_id]
        if closed.failure is not None:
            raise closed.failure
        assert closed.result is not None
        data = closed.result.model_dump()
        # as the real converter: without the handle's result type, the payload decodes to plain data
        return data if self.result_type is None else self.result_type.model_validate(data)


@dataclass(frozen=True)
class Closed:
    """What `describe()` reports of a workflow: its status and close time, and the result of a completed one."""

    status: WorkflowExecutionStatus
    close_time: datetime | None
    result: RunResult | HookOutput | None = None
    failure: WorkflowFailureError | None = None  # what a failed one's `result()` raises


async def connect_runner(  # noqa: PLR0913 - the heartbeat's facts
    state: State,
    pool: str = POOL,
    free: int = 10,
    *,
    machine: str = "m1",
    seen: datetime | None = None,
    signs_in: Mapping[str, SignIn] = MappingProxyType({}),
) -> list[str]:
    """Record a runner's heartbeat on `pool`, `free` slots free; return the pools whose capacity came back."""
    slots = [capacity.PoolSlots(pool=pool, slots=max(free, 1), free=free, harness_sign_ins=dict(signs_in))]
    async with state.sessions() as session:
        return await capacity.record(session, machine, slots, seen or utcnow())
