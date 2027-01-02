"""
The start kept for a background run while ready tasks wait, and the preview's same answer (`fact.api.kept_starts`).

acme's pool takes one run at a time and has benchmark tasks to run (`benchmark_env`), so each start is one decision.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from acme_github import DEEP, LATER, NEXT, READY
from benchmark_env import (
    BENCHMARKS,
    URL,
    add_tasks,
    hold_issues,
    make_current,
    temporal,  # noqa: F401 - fixture
)
from comparison_env import start_comparison
from fact.api.mirror import store
from fact.api.scheduler import start_next
from fact.api.scorer_tasks import keep_scorers
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run
from fact.core.scorers import ScorerRow, ScorerSpec
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from scheduler_env import SCHEDULE, FakeTemporal, set_due, write_config
from scoring_env import FIRST, SCORER, TASK, VERSION, ended_runs
from sqlalchemy import select, update
from task_repo import PROJECT, write

NIGHTLY = f"fact:{PROJECT}/nightly"
TASKS = [RunTrigger.SCHEDULER] * 3
EXTRA = (20, 21, 22, 23, 24)  # more ready issues, so one always waits


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    project = acme_home / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + BENCHMARKS, encoding="utf-8")
    schedule = {".fact/schedules/nightly.yaml": SCHEDULE.format(name="nightly"), ".fact/prompts/nightly.md": "Do it.\n"}
    write(acme_home, schedule)
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home, pool_cap=1)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
def acme_github(acme_github: MirrorGitHub) -> MirrorGitHub:
    acme_github.issues[NEXT].labels.append("priority:high")
    for n in EXTRA:
        acme_github.add(n, READY, "type:feature", body="Do it.\n\n## Acceptance criteria\n\n- [ ] it works\n")
    return acme_github


async def _pause(app: FastAPI, *, paused: bool) -> None:
    async with app.state.sessions() as session:
        await session.execute(update(Project).values(paused=paused))
        await session.commit()


async def _benchmarks_wait(app: FastAPI, client: AsyncClient) -> list[str]:
    """Open the timeline's fill of two benchmark tasks, starting nothing."""
    await _pause(app, paused=True)
    keys = await add_tasks(client)
    await make_current(app, client, "cfg-1")
    await _pause(app, paused=False)
    return keys


async def _past_starts(app: FastAPI, *triggers: RunTrigger, going: int | None = None) -> None:
    """Record starts of acme's, oldest first, holding no slot: all ended but the one at index `going`."""
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        for n, trigger in enumerate(triggers):
            at = FIRST + timedelta(minutes=n)
            run = Run(id=f"past{n}", workflow_id=f"past-{n}", project_id=project.id, task_key=f"gh:acme/app#{900 + n}")
            run.workflow_type, run.trigger, run.created_at, run.started_at = "standard", trigger, at, at
            run.holds_slot = False
            if n == going:
                run.status = RunStatus.RUNNING
            else:
                run.status, run.outcome, run.ended_at = RunStatus.FINISHED, RunOutcome.SUCCEEDED, at
            session.add(run)
        await session.commit()


async def _end_background(app: FastAPI) -> None:
    """End the benchmark run going, straight in the database: no event fills the pool."""
    async with app.state.sessions() as session:
        now = datetime.now(UTC)
        ended = {"status": RunStatus.FINISHED, "outcome": RunOutcome.SUCCEEDED, "started_at": now, "ended_at": now}
        await session.execute(update(Run).where(Run.trigger == RunTrigger.BENCHMARK).values(**ended))
        await session.commit()


async def _next_key(app: FastAPI) -> str | None:
    """Call `start_next` and return the key of the task it started a run of."""
    result = await start_next(app.state, PROJECT)
    if not result.started:
        return None
    async with app.state.sessions() as session:
        run = await session.get(Run, result.started[0].run_id)
        assert run is not None
        return run.task_key


async def _previewed(client: AsyncClient) -> list[str]:
    """Return the preview's order: each ready task nothing of its own holds, and the kept start before its task."""
    preview = (await client.get("/api/v1/scheduler/preview")).json()
    kept = {each["before"]: each["run"]["task_key"] for each in preview["background"]}
    order: list[str] = []
    for planned in preview["tasks"]:
        if planned["task"]["task_hold"] is None:
            key = planned["task"]["task_key"]
            order += [kept[key], key] if key in kept else [key]
    return order


@pytest.mark.usefixtures("temporal")
async def test_one_start_in_four_is_a_background_run_in_the_order_the_preview_shows(
    app: FastAPI, client: AsyncClient
) -> None:
    bench = await _benchmarks_wait(app, client)
    previewed = await _previewed(client)

    started = []
    for _ in range(8):
        started.append(await _next_key(app))
        await _free_slots(app)  # the issues' runs go on, so each start is another task's
        await _end_background(app)

    assert [n for n, key in enumerate(started) if key in bench] == [3, 7]
    assert started[:7] == previewed[:7]  # the preview plans one kept start: none other goes while its run does


@pytest.mark.parametrize(
    ("case", "first"),
    [
        ("a benchmark waits", "bench"),
        ("a comparison waits", "compared"),
        ("none waits", f"gh:acme/app#{NEXT}"),
        ("one goes", f"gh:acme/app#{NEXT}"),
        ("an urgent task waits", f"gh:acme/app#{LATER}"),
        ("a scheduled task is due", f"gh:acme/app#{NEXT}"),
    ],
)
@pytest.mark.usefixtures("temporal")
async def test_what_goes_on_the_kept_start(app: FastAPI, client: AsyncClient, case: str, first: str) -> None:
    bench = await _benchmarks_wait(app, client) if case != "none waits" else []
    if case == "a comparison waits":  # on the timeline's second task: it goes before the first
        await _pause(app, paused=True)
        await start_comparison(client, bench[1])
        await _pause(app, paused=False)
    if case == "one goes":
        await _past_starts(app, RunTrigger.SCORE, *TASKS, going=0)
    else:
        await _past_starts(app, *TASKS)
    if case == "an urgent task waits":
        await _priority(app, f"gh:acme/app#{LATER}", "urgent")
    if case == "a scheduled task is due":  # low, behind every other: the background run still never passes it
        await set_due(app, NIGHTLY)
        await _priority(app, NIGHTLY, "low")

    previewed = await _previewed(client)
    started = await _next_key(app)

    assert started == {"bench": bench[:1], "compared": bench[1:]}.get(first, [first])[0]
    assert previewed[0] == started


async def _priority(app: FastAPI, key: str, priority: str) -> None:
    async with app.state.sessions() as session:
        row = await store.find(session, key)
        assert row is not None
        row.priority = priority
        await session.commit()


async def test_a_run_asking_for_its_slot_back_goes_before_the_kept_start(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _benchmarks_wait(app, client)
    await _past_starts(app, *TASKS, going=2)
    async with app.state.sessions() as session:
        await session.execute(update(Run).where(Run.id == "past2").values(wants_slot_at=FIRST))
        await session.commit()

    result = await start_next(app.state, PROJECT)

    assert (result.granted, result.started) == (["past2"], [])
    assert temporal.started == []


@pytest.mark.usefixtures("temporal")
async def test_a_scoring_run_goes_first_then_what_a_person_asked_for_then_the_timeline(
    app: FastAPI, client: AsyncClient
) -> None:
    timeline, asked = await _benchmarks_wait(app, client)
    await _pause(app, paused=True)
    assert (await client.post(f"{URL}/run", json={"task_key": asked})).is_success
    await _pause(app, paused=False)
    await hold_issues(app)
    for n in EXTRA:
        await _hold(app, n)
    await ended_runs(app, 1)
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        await keep_scorers(session, project, [ScorerSpec(name=SCORER, sample=1.0, batch=10)], VERSION)
        await session.execute(update(ScorerRow).values(created_at=FIRST - timedelta(days=1)))
        await session.commit()

    assert await _next_key(app) == TASK  # still going below, so what comes next is the benchmarks'
    await _free_slots(app)
    started = await _next_key(app)
    await _free_slots(app)

    assert [started, await _next_key(app)] == [asked, timeline]


async def _free_slots(app: FastAPI) -> None:
    """Free the pool's slot while the runs go on."""
    async with app.state.sessions() as session:
        await session.execute(update(Run).values(holds_slot=False))
        await session.commit()


async def _hold(app: FastAPI, n: int) -> None:
    async with app.state.sessions() as session:
        row = await store.find(session, f"gh:acme/app#{n}")
        assert row is not None
        row.labels = [*row.labels, "fact:needs-human"]
        await session.commit()


@pytest.mark.usefixtures("temporal")
async def test_a_due_schedule_with_no_priority_goes_before_a_high_issue(app: FastAPI, client: AsyncClient) -> None:
    await set_due(app, NIGHTLY)

    previewed = await _previewed(client)

    assert previewed[:4] == [NIGHTLY, *(f"gh:acme/app#{n}" for n in (NEXT, LATER, DEEP))]
    assert await _next_key(app) == NIGHTLY
