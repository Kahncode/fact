"""
Benchmark runs and fills (`fact.api.benchmark_fills`, `benchmark_starts`, `benchmark_triggers`).

A benchmark run is a dry run of its task from its base SHA, fresh, started only when nothing ready waits: the fill runs
the two tasks side by side and each one's repetitions in turn, until every point is full (`benchmark_env`).
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from acme_github import NEXT
from benchmark_env import (
    BASE,
    URL,
    add_tasks,
    benchmark_runs,
    end_run,
    fill_through,
    hold_issues,
    make_current,
    settings,  # noqa: F401 - fixture
    temporal,  # noqa: F401 - fixture
)
from fact.api import benchmark_triggers
from fact.api.scheduler import start_next
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun, BenchmarkState
from fact.core.enums import RunTrigger
from fact.core.experiments import dump
from fact.core.models import Project, Run
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import FakeTemporal
from sqlalchemy import select, update
from task_repo import PROJECT


async def test_a_benchmark_run_is_dry_fresh_and_starts_only_when_no_ready_task_waits(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app, keep=NEXT)  # one ready task waits
    keys = await add_tasks(client)
    await make_current(app, client, "cfg-1")  # fills the pool: the ready task first, then the background runs

    assert temporal.started[0] == f"run-gh-acme-app-{NEXT}-1"
    runs = benchmark_runs(temporal)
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
    await hold_issues(app)
    keys = await add_tasks(client)
    await make_current(app, client, "cfg-1")

    done = await fill_through(client, temporal, "cfg-1")

    assert sorted(run.task.key for run in done) == sorted(keys * 2)  # each task's 2 repetitions, in turn
    assert [run.experiments for run in done] == [{}] * len(done)  # `always` gives every live run "on"
    points = {key: (await client.get(f"{URL}/tasks/{key}/points")).json() for key in keys}
    assert all(
        [(p["config_version"], p["runs"], p["full"]) for p in found] == [("cfg-1", 2, True)]
        for found in points.values()
    )

    await make_current(app, client, "cfg-1")  # made current again (a restart): the same key, nothing to fill
    asked = await client.post(f"{URL}/run", json={"task_key": keys[0]})  # Run: its point is full already
    assert asked.status_code == HTTPStatus.OK, asked.text
    await start_next(app.state, PROJECT)
    assert len(benchmark_runs(temporal)) == len(done)

    await make_current(app, client, "cfg-2")  # a new config version: a new point per task
    assert len((await fill_through(client, temporal, "cfg-2"))[len(done) :]) == len(done)  # 2 more per task
    async with app.state.sessions() as session:
        scored = list(await session.scalars(select(BenchmarkRun.scorers)))
    assert scored
    assert all(each == ["judge"] for each in scored)  # the listed scorers score every benchmark run


async def test_a_benchmark_task_says_where_it_stands_against_the_current_key_and_the_fill_how_far_it_is(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app)
    [key] = await add_tasks(client, 1)

    async def standing() -> tuple[str, int, int | None]:
        progress = (await client.get(f"{URL}/tasks/{key}")).json()["progress"]
        assert (await client.get(URL)).json()[0]["progress"] == progress  # the list says the same
        return progress["state"], progress["runs_ended"], progress["repetitions"]

    async def filled() -> tuple[int, int, int, list[str]] | None:
        fill = (await client.get(f"{URL}/fill")).json()
        return fill and (fill["tasks"], fill["runs_ended"], fill["runs"], fill["triggers"])

    assert (await standing(), await filled()) == (("never_run", 0, None), None)

    await make_current(app, client, "cfg-1")
    assert (await standing(), await filled()) == (("running", 0, 2), (1, 0, 2, ["config"]))
    await end_run(client, benchmark_runs(temporal)[0], "cfg-1")
    assert (await standing(), await filled()) == (("running", 1, 2), (1, 1, 2, ["config"]))
    await end_run(client, benchmark_runs(temporal)[1], "cfg-1")
    assert (await standing(), await filled()) == (("up_to_date", 2, 2), None)

    await _set_paused(app, paused=True)  # the new version's fill opens, and starts nothing
    await make_current(app, client, "cfg-2")
    assert (await standing(), await filled()) == (("waiting", 0, 2), (1, 0, 2, ["config"]))

    async with app.state.sessions() as session:  # a version made current with no fill for it (`on_change` off)
        await session.execute(update(BenchmarkState).values(config_version="cfg-3"))
        await session.commit()
    assert (await standing(), await filled()) == (("outdated", 0, None), None)


async def _set_paused(app: FastAPI, *, paused: bool) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=paused))
        await session.commit()


async def test_the_drift_cron_adds_a_point_of_the_current_key(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app)
    keys = await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    await fill_through(client, temporal, "cfg-1")
    current = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)  # made current at noon, whatever the clock says now
    async with app.state.sessions() as session:
        state = await session.scalar(select(BenchmarkState))
        assert state is not None
        state.current_at = current
        await session.commit()

    before = current.replace(hour=2, minute=0) + timedelta(days=1)  # the cron has not fired since
    assert await benchmark_triggers.drift_due(app.state, PROJECT, before) is False
    after = current.replace(hour=3, minute=5) + timedelta(days=1)
    await _set_paused(app, paused=True)
    assert await benchmark_triggers.drift_due(app.state, PROJECT, after) is False
    await _set_paused(app, paused=False)
    assert await benchmark_triggers.drift_due(app.state, PROJECT, after) is True
    await fill_through(client, temporal, "cfg-1")
    assert await benchmark_triggers.drift_due(app.state, PROJECT, after + timedelta(hours=1)) is False  # once per fire

    points = (await client.get(f"{URL}/tasks/{keys[0]}/points")).json()
    assert [(p["config_version"], p["runs"], p["full"]) for p in points] == [("cfg-1", 2, True)] * 2


async def test_compare_records_one_point_per_variant_with_the_variant_forced(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app)
    keys = await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    await fill_through(client, temporal, "cfg-1")
    before = len(benchmark_runs(temporal))

    unknown = await client.post(f"{URL}/compare", json={"experiment": "nope"})
    assert unknown.status_code == HTTPStatus.NOT_FOUND
    compared = await client.post(f"{URL}/compare", json={"experiment": "always"})
    assert compared.status_code == HTTPStatus.OK, compared.text
    runs = (await fill_through(client, temporal, "cfg-1"))[before:]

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
    await hold_issues(app)
    await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    before = len(await fill_through(client, temporal, "cfg-1"))

    compared = await client.post(f"{URL}/compare", json={"experiment": "rare"})
    assert compared.status_code == HTTPStatus.OK, compared.text
    runs = (await fill_through(client, temporal, "cfg-1"))[before:]

    got = sorted(sorted((name, a.variant) for name, a in run.experiments.items()) for run in runs)
    assert got == [[], [], [("rare", "on")], [("rare", "on")]]  # never `always`, which gives every live run "on"
    async with app.state.sessions() as session:  # the row says what the workflow was given
        rows = {row.id: row.experiments for row in await session.scalars(select(Run))}
    assert all(rows[run.run_id] == dump(run.experiments) for run in runs)
