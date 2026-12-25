"""
Benchmark runs and fills (`fact.api.benchmark_fills`, `benchmark_starts`, `benchmark_triggers`).

acme declares `benchmarks:` with 2 repetitions, scorer `judge` and a daily drift at 03:00; two benchmark tasks are
written by hand. A runner makes config versions current through the route-holds release, as `fact.worker.process`
does. A benchmark run is a dry run of its task from its base SHA, fresh, started only when nothing ready waits: the
fill runs the two tasks side by side and each one's repetitions in turn, until every point is full.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from acme_github import DEEP, LATER, NEXT, WAITING
from fact.api import benchmark_triggers
from fact.api.mirror import store
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.closed_runs import record_closed_runs
from fact.api.sync.run import sync_pass
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun, BenchmarkState
from fact.core.enums import RunOutcome, RunTrigger
from fact.core.experiments import dump
from fact.core.models import Project, Run
from fact.core.recovery_models import LostRun
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from runner_github_env import runner_headers
from scheduler_env import POOL, FakeTemporal, connect_runner, write_config
from sqlalchemy import select, update
from task_repo import PROJECT
from temporalio.service import RPCError, RPCStatusCode

URL = f"/api/v1/projects/{PROJECT}/benchmarks"
BASE = "b" * 40
FACT = "0.22.4"
BENCHMARKS = 'benchmarks:\n  repetitions: 2\n  scorers: [judge]\n  drift: "0 3 * * *"\n'


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    project = checkout / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + BENCHMARKS, encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=3)))
    reset_settings()
    yield Settings()
    reset_settings()


async def _hold_issues(app: FastAPI, keep: int | None = None) -> None:
    """Hold acme's ready issues (`fact:needs-human`) but `keep`, so no other or only that one waits."""
    async with app.state.sessions() as session:
        for n in (NEXT, LATER, DEEP, WAITING):
            row = await store.find(session, f"gh:acme/app#{n}")
            if row is not None and n != keep:
                row.labels = [*row.labels, "fact:needs-human"]
        await session.commit()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _tasks(client: AsyncClient, count: int = 2) -> list[str]:
    keys = []
    for n in range(count):
        added = await client.post(URL, json={"title": f"Bench {n}", "base_sha": {"acme/home": BASE}})
        assert added.status_code == HTTPStatus.CREATED, added.text
        keys.append(added.json()["key"])
    return keys


async def _current(app: FastAPI, client: AsyncClient, config: str) -> None:
    """Make config version `config` current, as a runner does."""
    body = {"build_id": f"factory12345+{config}", "fact_version": FACT}
    released = await client.post(
        f"/api/v1/runner/projects/{PROJECT}/route-holds/release",
        json=body,
        headers=await runner_headers(app, POOL),
    )
    assert released.status_code == HTTPStatus.OK, released.text


def _benchmark_runs(temporal: FakeTemporal) -> list[RunInput]:
    return [arg for _, arg in temporal.inputs.values() if isinstance(arg, RunInput) and "/bench-" in arg.task.key]


async def _end(client: AsyncClient, run: RunInput, config: str) -> None:
    """End the run as its worker records it: started on `config`, then finished."""
    started = {"status": "running", "started_at": datetime.now(UTC).isoformat()}
    started |= {"config_version": config, "fact_version": FACT}
    assert (await client.patch(f"/api/v1/runs/{run.run_id}", json=started)).status_code == HTTPStatus.OK
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run.run_id}", json=ended)).status_code == HTTPStatus.OK


async def _fill_through(
    client: AsyncClient, temporal: FakeTemporal, config: str, ended: tuple[RunInput, ...] = ()
) -> list[RunInput]:
    """End every benchmark run as it starts (but those `ended`), until none starts; return every one that started."""
    done: list[RunInput] = list(ended)
    while pending := [run for run in _benchmark_runs(temporal) if run not in done]:
        for run in pending:
            await _end(client, run, config)
            done.append(run)
    return done


async def test_a_benchmark_run_is_dry_fresh_and_starts_only_when_no_ready_task_waits(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app, keep=NEXT)  # one ready task waits
    keys = await _tasks(client)
    await _current(app, client, "cfg-1")  # fills the pool: the ready task first, then the background runs

    assert temporal.started[0] == f"run-gh-acme-app-{NEXT}-1"
    runs = _benchmark_runs(temporal)
    assert sorted(run.task.key for run in runs) == keys  # side by side, one run per task at a time
    assert len(temporal.started) == 1 + len(runs)  # the ready task's run, then the benchmark runs
    for run in runs:
        assert run.dry
        assert [(repo.full_name, repo.base_sha) for repo in run.repos] == [("acme/home", BASE)]
        assert (run.handoff_ref, run.instructions, run.resume_message) == (None, [], None)
    async with app.state.sessions() as session:
        rows = list(await session.scalars(select(Run).where(Run.id.in_([r.run_id for r in runs]))))
    assert {(row.trigger, row.dry, row.started_by) for row in rows} == {(RunTrigger.BENCHMARK, True, "scheduler")}


async def test_a_config_version_made_current_fills_its_point_to_repetitions_and_never_runs_a_full_one_again(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    keys = await _tasks(client)
    await _current(app, client, "cfg-1")

    done = await _fill_through(client, temporal, "cfg-1")

    assert sorted(run.task.key for run in done) == sorted(keys * 2)  # each task's 2 repetitions, in turn
    assert [run.experiments for run in done] == [{}] * len(done)  # `always` gives every live run "on"
    points = {key: (await client.get(f"{URL}/tasks/{key}/points")).json() for key in keys}
    assert all(
        [(p["config_version"], p["runs"], p["full"]) for p in found] == [("cfg-1", 2, True)]
        for found in points.values()
    )

    await _current(app, client, "cfg-1")  # made current again (a restart): the same key, nothing to fill
    asked = await client.post(f"{URL}/run", json={"task_key": keys[0]})  # Run: its point is full already
    assert asked.status_code == HTTPStatus.OK, asked.text
    await start_next(app.state, PROJECT)
    assert len(_benchmark_runs(temporal)) == len(done)

    await _current(app, client, "cfg-2")  # a new config version: a new point per task
    assert len((await _fill_through(client, temporal, "cfg-2"))[len(done) :]) == len(done)  # 2 more per task
    async with app.state.sessions() as session:
        scored = list(await session.scalars(select(BenchmarkRun.scorers)))
    assert scored
    assert all(each == ["judge"] for each in scored)  # the listed scorers score every benchmark run


async def test_a_lost_benchmark_run_starts_no_live_run_and_counts_as_no_repetition(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    keys = await _tasks(client, 1)
    await _current(app, client, "cfg-1")
    [lost] = _benchmark_runs(temporal)
    async with app.state.sessions() as session:
        run = await session.get(Run, lost.run_id)
        assert run is not None
        run.created_at = run.started_at = datetime.now(UTC) - timedelta(minutes=30)
        workflow_id = run.workflow_id
        await session.commit()
    temporal.errors[workflow_id] = RPCError("workflow not found", RPCStatusCode.NOT_FOUND, b"")

    assert await record_closed_runs(app.state) == [workflow_id]
    await _fill_through(client, temporal, "cfg-1", ended=(lost,))

    async with app.state.sessions() as session:
        run = await session.get(Run, lost.run_id)
        record = await session.get(LostRun, lost.run_id)
        live = list(await session.scalars(select(Run).where(Run.task_key == keys[0], Run.dry.is_(False))))
    assert run is not None
    assert record is not None
    assert (run.outcome, record.restart_run_id, live) == (RunOutcome.STOPPED, None, [])
    assert record.note is not None
    assert "dry run" in record.note
    [point] = (await client.get(f"{URL}/tasks/{keys[0]}/points")).json()
    assert (point["runs"], lost.run_id in point["run_ids"]) == (2, False)


async def test_a_dry_run_is_never_started_again_as_a_live_one(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    await _tasks(client, 1)
    await _current(app, client, "cfg-1")
    [dry] = _benchmark_runs(temporal)
    await _end(client, dry, "cfg-1")
    started = list(temporal.started)

    # as `fact dev` restarts the runs a breaking upgrade stopped (`fact.cli.restarts`)
    body = {"task_key": dry.task.key, "project": PROJECT, "override_deps": True, "restart_of": dry.run_id}
    refused = await client.post("/api/v1/runs", json=body)

    assert refused.status_code == HTTPStatus.CONFLICT
    assert "dry run" in refused.text
    assert temporal.started == started


async def _set_paused(app: FastAPI, *, paused: bool) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=paused))
        await session.commit()


async def test_the_drift_cron_adds_a_point_of_the_current_key(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    keys = await _tasks(client, 1)
    await _current(app, client, "cfg-1")
    await _fill_through(client, temporal, "cfg-1")
    current = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)  # made current at noon, whatever the clock says now
    async with app.state.sessions() as session:
        state = await session.scalar(select(BenchmarkState))
        assert state is not None
        state.current_at = current
        await session.commit()

    before = current.replace(hour=2, minute=0) + timedelta(days=1)  # the cron has not fired since
    assert await benchmark_triggers.drift_due(app.state, before) == []
    after = current.replace(hour=3, minute=5) + timedelta(days=1)
    await _set_paused(app, paused=True)
    assert await benchmark_triggers.drift_due(app.state, after) == []
    await _set_paused(app, paused=False)
    assert await benchmark_triggers.drift_due(app.state, after) == [PROJECT]
    await _fill_through(client, temporal, "cfg-1")
    assert await benchmark_triggers.drift_due(app.state, after + timedelta(hours=1)) == []  # once per fire

    points = (await client.get(f"{URL}/tasks/{keys[0]}/points")).json()
    assert [(p["config_version"], p["runs"], p["full"]) for p in points] == [("cfg-1", 2, True)] * 2


async def test_compare_records_one_point_per_variant_with_the_variant_forced(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    keys = await _tasks(client, 1)
    await _current(app, client, "cfg-1")
    await _fill_through(client, temporal, "cfg-1")
    before = len(_benchmark_runs(temporal))

    unknown = await client.post(f"{URL}/compare", json={"experiment": "nope"})
    assert unknown.status_code == HTTPStatus.NOT_FOUND
    compared = await client.post(f"{URL}/compare", json={"experiment": "always"})
    assert compared.status_code == HTTPStatus.OK, compared.text
    runs = (await _fill_through(client, temporal, "cfg-1"))[before:]

    variants = [run.experiments.get("always") for run in runs]  # `always` gives every live run "on"
    assert sorted(str(v.variant) if v else "default" for v in variants) == ["default", "default", "on", "on"]
    points = (await client.get(f"{URL}/tasks/{keys[0]}/points")).json()
    forced = sorted((p["experiment"], p["variant"], p["runs"]) for p in points if p["experiment"])
    assert forced == [("always", "default", 2), ("always", "on", 2)]
    async with app.state.sessions() as session:
        assert len(list(await session.scalars(select(BenchmarkPoint)))) == 3  # noqa: PLR2004 - the plain one and two


async def test_a_run_of_compare_takes_the_default_of_every_other_experiment(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    await _tasks(client, 1)
    await _current(app, client, "cfg-1")
    before = len(await _fill_through(client, temporal, "cfg-1"))

    compared = await client.post(f"{URL}/compare", json={"experiment": "rare"})
    assert compared.status_code == HTTPStatus.OK, compared.text
    runs = (await _fill_through(client, temporal, "cfg-1"))[before:]

    got = sorted(sorted((name, a.variant) for name, a in run.experiments.items()) for run in runs)
    assert got == [[], [], [("rare", "on")], [("rare", "on")]]  # never `always`, which gives every live run "on"
    async with app.state.sessions() as session:  # the row says what the workflow was given
        rows = {row.id: row.experiments for row in await session.scalars(select(Run))}
    assert all(rows[run.run_id] == dump(run.experiments) for run in runs)
