"""
Analyze scores first (`fact.api.analysis_requests`): the experiment's scorers, then its analysis, with no more action.

`always` lists the scorer `judge` (`experiments_env`): two ended runs took `on`, one the default, one was never exposed.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from experiments_env import BASE, ENDED, experiment_settings, exposed_runs, project_id
from fact.api import scorer_waits
from fact.api.analysis_requests import start_scored
from fact.api.scorer_tasks import keep_scorers
from fact.api.scorer_waits import waiting_runs
from fact.core.enums import RunOutcome, RunStatus
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow, ScorerSpec
from fact.core.settings import Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, planning_app
from scheduler_env import connect_runner
from sqlalchemy import select
from task_repo import PROJECT

SCORER = "judge"
EXPOSED = ["r-on-1", "r-on-2", "r-default"]  # oldest ended first


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield experiment_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        await connect_runner(application.state, f"{PROJECT}/local")
        await exposed_runs(application)
        await _version(application, "cfg-1")
        yield application


async def _version(app: FastAPI, version: str) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        await keep_scorers(session, project, [ScorerSpec(name=SCORER)], version)


async def _ended_run(app: FastAPI, run_id: str, *, forced: str | None = None, exposed: bool = True) -> None:
    async with app.state.sessions() as session:
        run = Run(id=run_id, workflow_id=f"wf-{run_id}", project_id=await project_id(app), task_key="gh:acme/app#5")
        run.workflow_type, run.status, run.outcome = "standard", RunStatus.FINISHED, RunOutcome.SUCCEEDED
        run.started_at, run.ended_at, run.holds_slot = ENDED, datetime.now(UTC), False
        run.forced_experiment, run.forced_variant = forced, "on" if forced else None
        session.add(run)
        await session.flush()
        if exposed:
            session.add(RunExposure(run_id=run_id, experiment="always", variant="on"))
        await session.commit()


async def _waiting(app: FastAPI) -> list[str]:
    async with app.state.sessions() as session:
        scorer = await session.scalar(select(ScorerRow).where(ScorerRow.name == SCORER))
        assert scorer is not None
        return await waiting_runs(session, scorer)


def _last(temporal: FakeTemporal, workflow: str) -> RunInput:
    return [spec for started, spec in temporal.started if started == workflow][-1]


def _count(temporal: FakeTemporal, workflow: str) -> int:
    return [started for started, _ in temporal.started].count(workflow)


async def _end(client: AsyncClient, run_id: str, outcome: str = "succeeded") -> None:
    now = datetime.now(UTC).isoformat()
    ended = {"status": "finished", "outcome": outcome, "started_at": now, "ended_at": now}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK


async def _score(client: AsyncClient, *run_ids: str, version: str = "cfg-1") -> None:
    score = [{"name": "quality", "value": 1, "scorer": SCORER, "scorer_version": version}]
    for run_id in run_ids:
        assert (await client.put(f"/api/v1/runs/{run_id}/scores", json=score)).status_code == HTTPStatus.OK


async def _left(client: AsyncClient) -> int | None:
    return (await client.get(f"{BASE}/always")).json()["runs_left_to_score"]


async def test_analyze_scores_both_arms_and_the_forced_runs_then_the_analysis_starts_by_itself(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await _ended_run(app, "r-forced", forced="always", exposed=False)
    await _ended_run(app, "r-forced-elsewhere", forced="rare")
    assert await _waiting(app) == []  # listed by the experiment, scored only once it is analysed
    assert await _left(client) is None

    asked = await client.post(f"{BASE}/always/analyze")

    assert asked.status_code == HTTPStatus.CREATED, asked.text
    expected = [*EXPOSED, "r-forced"]
    assert asked.json() == {"run_id": None, "runs_left_to_score": len(expected)}
    await _ended_run(app, "r-late")  # ended after the ask: the next analysis's
    scoring = _last(temporal, f"scorer-{SCORER}")
    assert scoring.scores_runs == expected
    assert (await client.post(f"{BASE}/always/analyze")).status_code == HTTPStatus.CONFLICT  # its scoring is going
    await _score(client, *expected[:-1])
    assert await _left(client) == 1
    await _score(client, expected[-1])
    assert _count(temporal, "analyze") == 0

    await _end(client, scoring.run_id)

    assert _count(temporal, "analyze") == 1
    assert await _left(client) is None
    assert (await client.post(f"{BASE}/always/analyze")).status_code == HTTPStatus.CONFLICT  # its run is going


async def test_a_second_analyze_scores_only_the_runs_ended_since_and_those_left_without_a_score(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post(f"{BASE}/always/analyze")
    await _score(client, *EXPOSED[1:])
    await _end(client, _last(temporal, f"scorer-{SCORER}").run_id)
    again = _last(temporal, f"scorer-{SCORER}")
    assert again.scores_runs == EXPOSED[:1]  # the one left out is given once more
    await _end(client, again.run_id)
    analysis = _last(temporal, "analyze")  # out of tries: it holds nothing back
    data = (await client.get(f"/api/v1/runner/runs/{analysis.run_id}/experiment")).json()
    assert data["unscored"] == {SCORER: 1}
    await _end(client, analysis.run_id)
    await _ended_run(app, "r-late")
    await _version(app, "cfg-2")
    assert await _waiting(app) == []  # a new version alone asks for nothing

    await client.post(f"{BASE}/always/analyze")

    assert _last(temporal, f"scorer-{SCORER}").scores_runs == [EXPOSED[0], "r-late"]


async def test_runs_a_sample_leaves_out_never_hide_the_runs_an_analysis_asked_for(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scorer_waits, "SCAN", 1)
    async with app.state.sessions() as session:
        scorer = await session.scalar(select(ScorerRow).where(ScorerRow.name == SCORER))
        assert scorer is not None
        scorer.sample, scorer.created_at = 1e-12, ENDED - timedelta(days=2)  # a rate that takes none of the runs
        older = Run(id="r-older", workflow_id="wf-older", project_id=scorer.project_id, task_key="gh:acme/app#5")
        older.workflow_type, older.status, older.outcome = "standard", RunStatus.FINISHED, RunOutcome.SUCCEEDED
        older.started_at = older.ended_at = ENDED - timedelta(days=1)  # fills the scan
        older.holds_slot = False
        session.add(older)
        await session.commit()

    await client.post(f"{BASE}/always/analyze")

    assert _last(temporal, f"scorer-{SCORER}").scores_runs == EXPOSED


async def test_a_scorer_that_reaches_the_failure_cap_lets_the_analysis_start_with_the_scores_there_are(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post(f"{BASE}/always/analyze")
    for _ in range(app.state.settings.concurrency.max_failed_runs):
        assert _count(temporal, "analyze") == 0
        await _end(client, _last(temporal, f"scorer-{SCORER}").run_id, "failed")

    assert _count(temporal, "analyze") == 1
    analysis = _last(temporal, "analyze").run_id
    data = (await client.get(f"/api/v1/runner/runs/{analysis}/experiment")).json()
    assert data["unscored"] == {SCORER: len(EXPOSED)}


async def test_the_sync_pass_starts_an_analysis_the_api_missed_the_last_score_of_and_only_once(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.post(f"{BASE}/always/analyze")
    async with app.state.sessions() as session:  # scored while no API heard of it
        session.add_all([RunScore(run_id=each, name="quality", value=1, scorer=SCORER) for each in EXPOSED])
        await session.commit()

    (run_id,) = await start_scored(app.state, PROJECT)

    assert _last(temporal, "analyze").run_id == run_id
    await _end(client, run_id)
    assert await start_scored(app.state, PROJECT) == []
    assert _count(temporal, "analyze") == 1
