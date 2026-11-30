"""Shared by the scheduler tests: a factory with project `acme` whose origin/main holds more ready tasks, and fakes."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fact.api import capacity
from fact.core.models import utcnow
from fact.core.types import RunResult
from httpx import AsyncClient
from starlette.datastructures import State
from task_repo import PROJECT, PROJECT_YAML, git, task_file, write
from temporalio.client import WorkflowExecutionStatus

BETA = "beta"


def write_config(tmp_path: Path, checkout: Path, *, pool_cap: int = 3, beta: Path | None = None) -> Path:
    """
    `acme` on origin/main: M1-02 (depth 1), M1-03 (waits on M1-02), M2-01 and M2-02 (depth 0); `broken` is skipped.

    `remote` has no checkout: its task source cannot be read without GitHub, so it offers nothing. Every project is on
    runner pool `local`, whose `max_concurrent_runs` is `pool_cap`; with `beta` (a `beta_tasks` checkout), so is it.
    """
    write(checkout, {"tasks/M2/01-next.md": task_file("M2-01", []), "tasks/M2/02-later.md": task_file("M2-02", [])})
    git(checkout, "add", "tasks/M2")  # M1-04 stays in the working tree only
    git(checkout, "commit", "-m", "more tasks")
    git(checkout, "push", "origin", "main")
    broken = tmp_path / "broken"  # a valid config, but not a git checkout: skipped, not fatal
    write(broken, {".fact/project.yaml": PROJECT_YAML})
    config = tmp_path / "fact.yaml"
    listed = f"  - name: {BETA}\n    home: acme/beta\n    path: {beta.as_posix()}\n" if beta else ""
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n"
        f"pools:\n  - name: local\n    max_concurrent_runs: {pool_cap}\n"
        f"projects:\n  - name: {PROJECT}\n    home: acme/home\n    path: {checkout.as_posix()}\n"
        f"  - name: remote\n    home: acme/remote\n  - name: broken\n    home: acme/b\n    path: {broken.as_posix()}\n"
        + listed,
        encoding="utf-8",
    )
    return config


def beta_tasks(checkout: Path) -> Path:
    """Make a copy of the acme checkout project `beta`'s: on origin/main, its own ready tasks M5-01 and M5-02."""
    git(checkout, "rm", "-r", "--quiet", "tasks")
    (checkout / "tasks" / "M1" / "04-local.md").unlink()  # the working-tree-only task
    write(checkout, {"tasks/M5/01-a.md": task_file("M5-01", []), "tasks/M5/02-b.md": task_file("M5-02", [])})
    git(checkout, "add", "tasks")
    git(checkout, "commit", "-m", "beta tasks")
    git(checkout, "push", "origin", "main")
    return checkout


async def add_run(client: AsyncClient, n: int, task_key: str, trigger: str = "manual", **update: str) -> None:
    body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": task_key, "workflow_type": "standard"}
    body["trigger"] = trigger
    run = (await client.post("/api/v1/run-records", json=body)).json()
    if update:
        await client.patch(f"/api/v1/runs/{run['id']}", json=update)


class FakeTemporal:
    """`app.state.temporal` whose client records each started workflow id and each signal; `forbid` fails any use."""

    address = "test"

    def __init__(self, *, forbid: bool = False) -> None:
        self.forbid = forbid
        self.started: list[str] = []
        self.inputs: dict[str, tuple[str, object]] = {}  # workflow id -> (workflow type, its input)
        self.signals: list[tuple[str, str]] = []  # (workflow id, signal name)
        self.closed: dict[str, Closed] = {}  # workflow id -> how it closed; any other is open

    async def client(self) -> FakeTemporal:
        assert not self.forbid, "the tick touched Temporal"
        return self

    async def start_workflow(
        self, wf_type: str, arg: object, *, id: str, task_queue: str  # noqa: A002, ARG002
    ) -> None:
        self.started.append(id)
        self.inputs[id] = (wf_type, arg)

    def get_workflow_handle(self, workflow_id: str) -> FakeHandle:
        return FakeHandle(self, workflow_id)

    async def list_schedules(self) -> AsyncIterator[object]:
        """No Schedule: the task sync finds nothing of its own to delete."""
        return _nothing()


async def _nothing() -> AsyncIterator[object]:
    for item in ():
        yield item


class FakeHandle:
    def __init__(self, temporal: FakeTemporal, workflow_id: str) -> None:
        self.temporal, self.workflow_id = temporal, workflow_id

    async def signal(self, name: str) -> None:
        self.temporal.signals.append((self.workflow_id, name))

    async def describe(self) -> Closed:
        return self.temporal.closed.get(self.workflow_id, Closed(WorkflowExecutionStatus.RUNNING, None))

    async def result(self, *, result_type: type[RunResult]) -> RunResult:
        closed = self.temporal.closed[self.workflow_id]
        assert closed.result is not None
        return result_type.model_validate(closed.result.model_dump())


@dataclass(frozen=True)
class Closed:
    """What `describe()` reports of a workflow: its status and close time, and the result of a completed one."""

    status: WorkflowExecutionStatus
    close_time: datetime | None
    result: RunResult | None = None


async def connect_runner(  # noqa: PLR0913 - what a heartbeat says
    state: State,
    pool: str = "local",
    free: int = 10,
    *,
    machine: str = "m1",
    paused_until: datetime | None = None,
    seen: datetime | None = None,
) -> list[str]:
    """Record a runner's heartbeat on `pool` with `free` slots free; return the pools whose capacity came back."""
    slots = [capacity.PoolSlots(pool=pool, slots=max(free, 1), free=free)]
    async with state.sessions() as session:
        return await capacity.record(session, machine, slots, paused_until, seen or utcnow())
