"""
Scoring runs (`fact.api.scoring_starts`): background runs `start_next` starts only when nothing else waits.

acme's ready issues are held (`fact:needs-human`) unless a test needs one waiting; its scorer `judge` (batch 10) is
kept as a version reports it (`keep_scorers`). 25 ended runs, a minute apart; Score past runs over all of them starts
three scoring runs one after another, each a dry run of the scorer task with its ten (then five) runs in its input.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import scorer_waits
from fact.api.mirror import store
from fact.api.mirror.compute import is_marked_ready
from fact.api.run_start import active_run_id
from fact.api.scheduler import start_next
from fact.api.scorer_tasks import keep_scorers
from fact.api.scorer_waits import MAX_TRIES, waiting_runs
from fact.api.sync.budget import Deadline
from fact.core.enums import RunTrigger
from fact.core.models import Project, Run
from fact.core.scorers import ScorerRow, ScorerSpec, sampled
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from runner_github_env import EMPTY_VERSION, runner_headers
from scheduler_env import FakeTemporal, connect_runner, write_config
from scoring_env import FIRST, SCORER, TASK, VERSION, ended_runs
from sqlalchemy import select
from task_repo import PROJECT


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home, pool_cap=3)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _hold_issues(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        for n in (4, 5, 6, 7):
            row = await store.find(session, f"gh:acme/app#{n}")
            if row is not None:
                row.labels = [*row.labels, "fact:needs-human"]
        await session.commit()


async def _scorer(app: FastAPI, *, sample: float = 0.0, batch: int = 10) -> ScorerRow:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        await keep_scorers(session, project, [ScorerSpec(name=SCORER, sample=sample, batch=batch)], VERSION)
        row = await session.scalar(select(ScorerRow).where(ScorerRow.name == SCORER))
        assert row is not None
        return row


def _scoring(temporal: FakeTemporal) -> list[RunInput]:
    return [arg for _, arg in temporal.inputs.values() if isinstance(arg, RunInput) and arg.task.key == TASK]


async def _score_and_end(client: AsyncClient, run: RunInput) -> None:
    score = [{"name": "quality", "value": 1, "scorer": SCORER, "scorer_version": VERSION}]
    for scored in run.scores_runs:
        assert (await client.put(f"/api/v1/runs/{scored}/scores", json=score)).status_code == HTTPStatus.OK
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run.run_id}", json=ended)).status_code == HTTPStatus.OK


async def test_score_past_runs_over_25_runs_starts_three_scoring_runs_one_after_another(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    runs = await ended_runs(app, 25)
    await _scorer(app)
    assert _scoring(temporal) == []  # sample 0: nothing waits before a range asks

    window = {"start": (FIRST - timedelta(hours=1)).isoformat(), "end": (FIRST + timedelta(hours=1)).isoformat()}
    asked = await client.post(f"/api/v1/projects/{PROJECT}/scorers/{SCORER}/score", json=window)
    assert asked.status_code == HTTPStatus.OK, asked.text
    assert asked.json()["waiting"] == len(runs)

    batches: list[list[str]] = []
    for _ in range(3):
        started = _scoring(temporal)
        assert len(started) == len(batches) + 1  # one at a time: the next waits for this one's end
        assert (await start_next(app.state, PROJECT)).started == []
        run = started[-1]
        assert run.dry is not None
        batches.append(run.scores_runs)
        await _score_and_end(client, run)

    assert batches == [runs[:10], runs[10:20], runs[20:]]
    assert len(_scoring(temporal)) == len(batches)  # every run scored: no fourth
    async with app.state.sessions() as session:
        rows = list(await session.scalars(select(Run).where(Run.task_key == TASK).order_by(Run.created_at)))
    assert [row.scores_runs for row in rows] == batches
    assert {(row.trigger, row.dry) for row in rows} == {(RunTrigger.SCORE, True)}


async def _end(client: AsyncClient, run: RunInput, outcome: str = "succeeded", version: str = VERSION) -> None:
    ended = {"status": "finished", "outcome": outcome, "ended_at": datetime.now(UTC).isoformat()}
    ended["config_version"] = version  # the version it ran, as its worker records it
    assert (await client.patch(f"/api/v1/runs/{run.run_id}", json=ended)).status_code == HTTPStatus.OK


async def _score_past_runs(client: AsyncClient) -> None:
    window = {"start": (FIRST - timedelta(hours=1)).isoformat(), "end": (FIRST + timedelta(hours=1)).isoformat()}
    asked = await client.post(f"/api/v1/projects/{PROJECT}/scorers/{SCORER}/score", json=window)
    assert asked.status_code == HTTPStatus.OK, asked.text


async def test_a_run_left_unscored_is_taken_by_the_next_batch_until_its_tries_are_spent(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    runs = await ended_runs(app, 3)
    scorer = await _scorer(app)
    await _score_past_runs(client)
    score = [{"name": "quality", "value": 1, "scorer": SCORER, "scorer_version": VERSION}]

    first = _scoring(temporal)[-1]
    assert first.scores_runs == runs
    for scored in (runs[0], runs[2]):  # the scorer left runs[1] out of its answer
        assert (await client.put(f"/api/v1/runs/{scored}/scores", json=score)).status_code == HTTPStatus.OK
    await _end(client, first)

    batches = [run.scores_runs for run in _scoring(temporal)]
    assert batches == [runs, [runs[1]]]  # the next batch takes it again
    for _ in range(MAX_TRIES - 1):
        await _end(client, _scoring(temporal)[-1], version="cfg-2")  # skipped again: tries count across versions

    assert len(_scoring(temporal)) == MAX_TRIES  # its tries spent: it no longer waits, nothing starts on it
    assert (await start_next(app.state, PROJECT)).started == []
    async with app.state.sessions() as session:
        assert await waiting_runs(session, await session.merge(scorer)) == []


async def test_failing_scoring_runs_stop_starting_at_the_failure_cap(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _hold_issues(app)
    await ended_runs(app, 2)
    await _scorer(app)
    await _score_past_runs(client)
    cap = app.state.settings.concurrency.max_failed_runs

    for _ in range(cap):
        await _end(client, _scoring(temporal)[-1], "failed")  # the scorer raised: nothing scored

    assert len(_scoring(temporal)) == cap  # held: no run after the cap's, however often the pool fills
    assert (await start_next(app.state, PROJECT)).started == []
    async with app.state.sessions() as session:
        task = await store.find(session, TASK)
        assert task is not None
        assert "fact:needs-human" in task.labels  # held as every task: a person's Reschedule releases it
    scorers = f"/api/v1/projects/{PROJECT}/scorers"
    assert (await client.get(f"{scorers}/{SCORER}")).json()["held"] is True
    assert [each["held"] for each in (await client.get(scorers)).json()] == [True]

    released = await client.post(f"/api/v1/projects/{PROJECT}/tasks/{TASK}/release", json={"instructions": ""})

    assert released.status_code == HTTPStatus.OK, released.text
    assert (await client.get(f"{scorers}/{SCORER}")).json()["held"] is False


async def test_a_scoring_run_never_starts_while_a_ready_task_waits(app: FastAPI, temporal: FakeTemporal) -> None:
    await ended_runs(app, 3)
    await _scorer(app, sample=1.0)
    async with app.state.sessions() as session:
        row = await session.scalar(select(ScorerRow))
        assert row is not None
        row.created_at = FIRST - timedelta(days=1)  # the runs ended since it appeared: sample 1 takes them all
        await session.commit()

    first = await start_next(app.state, PROJECT)

    assert len(first.started) == 1
    assert first.started[0].workflow_type != f"scorer-{SCORER}"
    assert _scoring(temporal) == []
    await _hold_issues(app)
    second = await start_next(app.state, PROJECT)
    assert len(scoring := _scoring(temporal)) == 1, second
    assert scoring[0].scores_runs
    async with app.state.sessions() as session:  # the scoring run is its scorer task's, never the scored task's
        assert await active_run_id(session, PROJECT, TASK) == scoring[0].run_id
        assert await active_run_id(session, PROJECT, "gh:acme/app#4") != scoring[0].run_id


async def test_a_scorer_task_is_never_ready_nor_listed_and_closes_with_its_scorer(
    app: FastAPI, client: AsyncClient
) -> None:
    await _scorer(app)
    listed = await client.get(f"/api/v1/projects/{PROJECT}/tasks", params={"scope": "all"})
    assert TASK not in [t["key"] for t in listed.json()["tasks"]]
    async with app.state.sessions() as session:
        task = await store.find(session, TASK)
        assert task is not None
        assert task.state == "open"
        assert not is_marked_ready(task)
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        await keep_scorers(session, project, [], "cfg-2")
        await session.refresh(task)
        assert (task.state, task.close_reason) == ("closed", "deleted")


async def test_a_versions_scorers_reported_with_its_repositories_are_kept_with_their_tasks(
    app: FastAPI, client: AsyncClient
) -> None:
    url = f"/api/v1/runner/projects/{PROJECT}/repositories"
    runner = await runner_headers(app, f"{PROJECT}/local")
    scorers = [{"name": SCORER, "sample": 0.25, "batch": 5}, {"name": "other"}]
    repositories = [{"full_name": "acme/app", "role": "app"}]
    version = {**EMPTY_VERSION, "repositories": repositories, "scorers": scorers, "config_version": "v1"}
    assert (await client.put(url, json=version, headers=runner)).status_code == HTTPStatus.OK
    assert (
        await client.put(url, json={**version, "scorers": scorers[:1], "config_version": "v2"}, headers=runner)
    ).status_code == HTTPStatus.OK

    async with app.state.sessions() as session:
        rows = {row.name: row for row in await session.scalars(select(ScorerRow))}
        other = await store.find(session, f"fact:{PROJECT}/scorer-other")
        judge = await store.find(session, TASK)
    assert (rows[SCORER].sample, rows[SCORER].batch, rows[SCORER].version) == (0.25, 5, "v2")
    assert rows[SCORER].deleted_at is None
    assert rows["other"].deleted_at is not None  # gone from v2: deleted, its task closed
    assert other is not None
    assert judge is not None
    assert (judge.state, judge.workflow, other.state) == ("open", f"scorer-{SCORER}", "closed")


async def test_runs_a_sample_left_out_never_stop_a_newer_sampled_run_from_being_scored(
    app: FastAPI, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scorer_waits, "SCAN", 2)
    await _hold_issues(app)
    runs = await ended_runs(app, 40)
    rate = 0.5
    left = [run_id for run_id in runs if not sampled(SCORER, run_id, rate)][:7]
    newer = next(run_id for run_id in runs if sampled(SCORER, run_id, rate))
    scorer = await _scorer(app, sample=rate)
    async with app.state.sessions() as session:
        (await session.get(ScorerRow, scorer.id)).created_at = FIRST
        for run in await session.scalars(select(Run).where(Run.id.in_(runs))):
            considered = [*left, newer]
            minutes = considered.index(run.id) if run.id in considered else -60
            run.ended_at = FIRST + timedelta(minutes=minutes)
        await session.commit()
    for _ in left:
        await start_next(app.state, PROJECT)
    assert [run.scores_runs for run in _scoring(temporal)] == [[newer]]
