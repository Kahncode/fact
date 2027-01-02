"""
An upgrade's restarts: a project's runner says it serves the API's version, and its runs past the drain limit move on.

`docs/spec/upgrades.md`, Upgrades, 4 and 5. No worker runs, so a run ends when the test records it; times past a limit
are written back into the database rather than waited for.
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.api.factory_versions import record_current
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.upgrade_restarts import CLAIM_LEASE
from fact.core.models import Run
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.version_models import FactoryVersion, UpgradeRestart
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from runner_github_env import runner_headers
from scheduler_env import POOL, connect_runner, write_config
from sqlalchemy import select, update
from task_repo import PROJECT
from temporalio.service import RPCError, RPCStatusCode
from upgrade_env import NEW, OLD, Temporal, run_of, served

CONFIG = "e" * 40


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home, pool_cap=1)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> Temporal:
    """Acme's issues synced, a runner with free slots, and the API upgraded from OLD to NEW a moment ago."""
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = Temporal(NEW)
    await connect_runner(app.state)
    await record_current(app.state.sessions, OLD, "0.1.0")
    await record_current(app.state.sessions, NEW, "0.1.1")
    app.state.factory_version = (NEW, "0.1.1")
    return app.state.temporal


async def _set(app: FastAPI, *statements: object) -> None:
    async with app.state.sessions() as session:
        for statement in statements:
            await session.execute(statement)
        await session.commit()


async def _running(app: FastAPI, sha: str) -> Run:
    """Start acme's next task on `sha`'s version."""
    run_id = (await start_next(app.state, PROJECT)).started[0].run_id
    values = {"status": "running", "worker_version": f"{sha[:12]}+{CONFIG}"}
    await _set(app, update(Run).where(Run.id == run_id).values(**values))
    return await run_of(app, run_id)


async def _stopped(app: FastAPI, run_id: str) -> None:
    """End the run as its stop does, without filling its pool: the scheduler would start the task itself."""
    await _set(app, update(Run).where(Run.id == run_id).values(status="finished", outcome="stopped", holds_slot=False))


async def _past_the_drain_limit(app: FastAPI) -> None:
    since = datetime.now(UTC) - app.state.settings.upgrade.drain_limit
    await _set(app, update(FactoryVersion).where(FactoryVersion.factory_sha == OLD).values(superseded_at=since))


async def _restart(app: FastAPI, run_id: str) -> UpgradeRestart | None:
    async with app.state.sessions() as session:
        return await session.get(UpgradeRestart, run_id)


async def _runs_of(app: FastAPI, task_key: str) -> int:
    async with app.state.sessions() as session:
        return len((await session.scalars(select(Run.id).where(Run.task_key == task_key))).all())


async def test_a_run_past_the_drain_limit_stops_and_its_task_starts_again_once_with_two_runners(
    client: AsyncClient, app: FastAPI, temporal: Temporal
) -> None:
    run = await _running(app, OLD)
    runners = [await runner_headers(app, POOL, machine) for machine in ("pc", "laptop")]

    async def both(sha: str = NEW) -> None:
        await asyncio.gather(*(served(client, sha, headers) for headers in runners))

    await both()
    assert temporal.cancelled == []  # the old version still drains
    await _past_the_drain_limit(app)
    await both(OLD)  # neither serves the API's version yet
    assert temporal.cancelled == []

    await both()
    await both()

    assert temporal.cancelled == [(run.workflow_id, "upgrade")]
    assert await _runs_of(app, run.task_key) == 1  # it has not stopped yet
    await _stopped(app, run.id)
    await both()
    await both()
    assert await _runs_of(app, run.task_key) == 2  # noqa: PLR2004 - the stopped run and one more
    restart = await _restart(app, run.id)
    assert restart is not None
    assert (restart.done_at is not None, restart.note) == (True, None)


async def test_a_run_of_the_current_version_or_of_a_project_the_runner_does_not_serve_is_left_alone(
    client: AsyncClient, app: FastAPI, temporal: Temporal
) -> None:
    run = await _running(app, NEW)
    await _past_the_drain_limit(app)
    await served(client, NEW, await runner_headers(app, POOL))
    await _set(app, update(Run).where(Run.id == run.id).values(worker_version=f"{OLD[:12]}+{CONFIG}"))
    await served(client, NEW, await runner_headers(app, "remote/docker"))

    assert (temporal.cancelled, await _restart(app, run.id)) == ([], None)


async def test_the_runs_of_a_project_the_new_version_refused_go_on_but_its_built_in_ones_move_on(
    client: AsyncClient, app: FastAPI, temporal: Temporal
) -> None:
    run = await _running(app, OLD)
    built_in = {
        "workflow_id": "run-gate-1",
        "project": "acme",
        "task_key": "fact:acme/gate-r1.ask-1",
        "workflow_type": "gate_chat",
    }
    edit_id = (await client.post("/api/v1/run-records", json=built_in)).json()["id"]
    values = {"status": "running", "worker_version": f"{OLD[:12]}+{CONFIG}", "built_in": True}
    await _set(app, update(Run).where(Run.id == edit_id).values(**values))
    await _past_the_drain_limit(app)
    temporal.workflow_service.refused["wf-acme"] = OLD
    runner = await runner_headers(app, POOL)

    await served(client, NEW, runner)
    assert temporal.cancelled == [("run-gate-1", "upgrade")]
    assert await _restart(app, run.id) is None

    temporal.workflow_service.refused.clear()  # a version of its loads
    await served(client, NEW, runner)
    assert temporal.cancelled[1:] == [(run.workflow_id, "upgrade")]


async def test_a_run_not_stopped_within_the_stop_limit_is_terminated_and_its_task_starts_again(
    client: AsyncClient, app: FastAPI, temporal: Temporal
) -> None:
    run = await _running(app, OLD)
    await _past_the_drain_limit(app)
    runner = await runner_headers(app, POOL)
    await served(client, NEW, runner)
    late = datetime.now(UTC) - app.state.settings.upgrade.stop_limit
    await _set(app, update(UpgradeRestart).values(stop_at=late))

    await served(client, NEW, runner)
    await served(client, NEW, runner)

    assert temporal.terminated == [(run.workflow_id, "upgrade")]
    assert await _runs_of(app, run.task_key) == 2  # noqa: PLR2004


@pytest.mark.parametrize("started", [False, True])
async def test_the_claim_of_a_call_that_died_is_taken_over_and_starts_no_task_twice(
    client: AsyncClient, app: FastAPI, temporal: Temporal, *, started: bool
) -> None:
    run = await _running(app, OLD)
    await _past_the_drain_limit(app)
    runner = await runner_headers(app, POOL)
    await served(client, NEW, runner)
    await _stopped(app, run.id)
    died = datetime.now(UTC)
    if started:  # the call started its task, then died before recording it
        again = {"workflow_id": "run-again", "project": "acme", "task_key": run.task_key, "workflow_type": "std"}
        assert (await client.post("/api/v1/run-records", json=again)).is_success
    before = await _runs_of(app, run.task_key)
    await _set(app, update(UpgradeRestart).values(claimed_at=died))

    await served(client, NEW, runner)
    working = await _runs_of(app, run.task_key)  # the claim may be of a call still working: left
    stale = died - CLAIM_LEASE - timedelta(seconds=1)
    await _set(app, update(UpgradeRestart).values(claimed_at=stale))
    await served(client, NEW, runner)

    assert working == before
    assert await _runs_of(app, run.task_key) == 2  # noqa: PLR2004 - the stopped run and one more
    restart = await _restart(app, run.id)
    assert restart is not None
    assert restart.done_at is not None
    assert temporal.terminated == []


async def test_a_restart_temporal_did_not_take_is_tried_again_at_the_next_call(
    client: AsyncClient, app: FastAPI, temporal: Temporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = await _running(app, OLD)
    await _past_the_drain_limit(app)
    runner = await runner_headers(app, POOL)
    await served(client, NEW, runner)

    async def down(*_args: object, **_kwargs: object) -> None:
        msg = "Temporal is unavailable"
        raise RPCError(msg, RPCStatusCode.UNAVAILABLE, b"")

    with monkeypatch.context() as patched:
        patched.setattr(temporal, "start_workflow", down)
        await _stopped(app, run.id)
        await served(client, NEW, runner)
        restart = await _restart(app, run.id)
        assert restart is not None
        assert restart.done_at is None
    await served(client, NEW, runner)

    restart = await _restart(app, run.id)
    assert restart is not None
    assert (restart.done_at is not None, restart.note) == (True, None)
    assert _task_of(temporal.started[-1]) == _task_of(run.workflow_id)


def _task_of(workflow_id: str) -> str:
    """`run-gh-acme-app-5-2` (the task's second run) -> `gh-acme-app-5`."""
    return workflow_id.removeprefix("run-").rpartition("-")[0]
