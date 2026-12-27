"""
A comparison's report (`fact.api.analysis_requests`, `comparison_reports`): when it is written, once, and what it reads.

acme's benchmarks list the scorer `judge`, reported here, so a comparison's runs wait for its scores.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from http import HTTPStatus

import pytest
from benchmark_env import (
    end_run,
    fill_through,
    settings,  # noqa: F401 - fixture
    temporal,  # noqa: F401 - fixture
)
from comparison_env import COMPARISONS, RARE, going_runs, read_comparison, ready, start_comparison
from fact.api import scheduler
from fact.api.analysis_requests import start_scored
from fact.api.comparison_steps import settle_project
from fact.api.scorer_tasks import keep_scorers
from fact.core.comparison_data import ComparisonReport
from fact.core.enums import OutputType
from fact.core.experiments import REPORT_KEY
from fact.core.models import Project, Run, RunOutputRow
from fact.core.scorers import ScorerSpec
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import FakeTemporal
from sqlalchemy import select
from task_repo import PROJECT

REPORT = {
    "next_step": "try_live",
    "best_variant": "on",
    "summary": "on costs less and succeeds as often.",
    "ranking": [{"variant": "on", "reason": "Cheaper."}, {"variant": "default", "reason": "As good."}],
    "report": "## What changed\n\non costs less.",
}


async def _judge(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        await keep_scorers(session, project, [ScorerSpec(name="judge")], "cfg-1")


def _analyses(temporal: FakeTemporal) -> list[RunInput]:
    return [arg for _, arg in temporal.inputs.values() if isinstance(arg, RunInput) and "/analyze-" in arg.task.key]


async def _score(client: AsyncClient, *run_ids: str) -> None:
    score = [{"name": "judge", "value": 0.5, "scorer": "judge", "scorer_version": "cfg-1"}]
    for run_id in run_ids:
        assert (await client.put(f"/api/v1/runs/{run_id}/scores", json=score)).status_code == HTTPStatus.OK


async def test_a_finished_comparison_gets_one_report_once_its_last_run_is_scored(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    await _judge(app)
    comparison_id = await start_comparison(client, key, each=1)
    [first] = going_runs(temporal)
    await end_run(client, first, "cfg-1", reached=RARE)
    assert (await read_comparison(client, comparison_id))["runs_left_to_score"] is None  # it goes on: none is asked
    [last] = [run for run in going_runs(temporal, first) if run.task.key == key]
    await end_run(client, last, "cfg-1", reached=RARE)

    scoring = await read_comparison(client, comparison_id)
    assert (scoring["state"], scoring["runs_left_to_score"]) == ("finished", 2)
    await _score(client, first.run_id)
    assert (await read_comparison(client, comparison_id))["runs_left_to_score"] == 1
    assert await start_scored(app.state, PROJECT) == []
    await _score(client, last.run_id)
    [run_id] = await start_scored(app.state, PROJECT)

    [analysis] = _analyses(temporal)
    assert (analysis.run_id, analysis.task.key) == (run_id, f"fact:{PROJECT}/analyze-comparison.{comparison_id}")
    going = await read_comparison(client, comparison_id)
    assert (going["runs_left_to_score"], going["analysis_run_id"], going["report"]) == (None, run_id, None)
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": "2026-12-26T09:00:00Z"}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK
    await settle_project(app.state, PROJECT)
    assert await start_scored(app.state, PROJECT) == []
    assert len(_analyses(temporal)) == 1


async def test_a_comparison_whose_last_runs_end_was_missed_by_a_restart_is_reported_on_at_the_next_pass(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    [key] = await ready(app, client)
    comparison_id = await start_comparison(client, key, each=1)
    [first] = going_runs(temporal)
    await end_run(client, first, "cfg-1", reached=RARE)
    [last] = going_runs(temporal, first)

    async def restarted(*_: object) -> None:
        """Do nothing: the API stops before it handles the run's end."""

    with monkeypatch.context() as patched:
        patched.setattr(scheduler, "settle_project", restarted)
        patched.setattr(scheduler, "start_scored", restarted)
        patched.setattr(scheduler, "start_ready", restarted)
        await end_run(client, last, "cfg-1", reached=RARE)
    assert _analyses(temporal) == []

    for _ in range(2):  # what each sync pass of the project does
        await settle_project(app.state, PROJECT)
        await start_scored(app.state, PROJECT)

    assert (await read_comparison(client, comparison_id))["state"] == "finished"
    assert len(_analyses(temporal)) == 1


async def test_a_stopped_comparison_is_reported_on_only_once_asked_and_its_runs_are_scored(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    await _judge(app)
    comparison_id = await start_comparison(client, key)
    analyze = f"{COMPARISONS}/{comparison_id}/analyze"
    assert (await client.post(analyze)).status_code == HTTPStatus.CONFLICT  # it goes on
    [first] = going_runs(temporal)
    await end_run(client, first, "cfg-1", reached=RARE)
    [going] = [run for run in going_runs(temporal, first) if run.task.key == key]
    await client.post(f"{COMPARISONS}/{comparison_id}/stop")
    await _score(client, first.run_id)

    assert await start_scored(app.state, PROJECT) == []
    asked = await client.post(analyze)
    assert (asked.status_code, asked.json()) == (HTTPStatus.CREATED, {"run_id": None, "runs_left_to_score": 1})
    assert _analyses(temporal) == []  # its run in progress has not ended yet
    assert (await client.post(analyze)).status_code == HTTPStatus.CONFLICT
    await end_run(client, going, "cfg-1", outcome="stopped")

    assert len(_analyses(temporal)) == 1
    assert (await client.post(analyze)).status_code == HTTPStatus.CONFLICT  # its analysis is going


async def test_the_agent_is_given_each_arms_results_and_the_task_left_out_with_why(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    missed, kept = await ready(app, client, 2)
    comparison_id = await start_comparison(client, missed, kept, each=1)
    [first, *_] = going_runs(temporal)
    await end_run(client, first, "cfg-1")  # `missed` never reaches the experiment
    await fill_through(client, temporal, "cfg-1", (first,), reached=RARE)
    [analysis] = _analyses(temporal)

    data = (await client.get(f"/api/v1/runner/runs/{analysis.run_id}/comparison")).json()

    assert (data["comparison"], data["experiment"], data["ending"]) == (comparison_id, RARE, "finished")
    assert [(arm["variant"], arm["ended"], arm["succeeded"]) for arm in data["results"]] == [
        ("on", 1, 1),
        ("default", 1, 1),
    ]
    out, counted = data["tasks"]
    assert (out["key"], bool(out["left_out"]), out["results"]) == (missed, True, [])
    assert (counted["key"], counted["left_out"], len(counted["results"])) == (kept, None, 2)
    assert {run["task_key"] for run in data["runs"]} == {kept}
    of_experiment = await client.get(f"/api/v1/runner/runs/{analysis.run_id}/experiment")
    assert of_experiment.status_code == HTTPStatus.NOT_FOUND


async def test_the_read_gives_the_latest_report_and_the_list_its_next_step_and_line(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await ready(app, client)
    comparison_id = await start_comparison(client, key, each=1)
    await fill_through(client, temporal, "cfg-1", reached=RARE)
    [analysis] = _analyses(temporal)
    async with app.state.sessions() as session:
        assert await session.get(Run, analysis.run_id) is not None
        report = ComparisonReport.model_validate(REPORT)
        session.add(
            RunOutputRow(
                run_id=analysis.run_id,
                key=REPORT_KEY,
                output_type=OutputType.REPORT,
                state=report.next_step,
                data=report.model_dump(),
            )
        )
        await session.commit()

    read = await read_comparison(client, comparison_id)
    [listed] = (await client.get(COMPARISONS)).json()

    assert {name: read["report"][name] for name in REPORT} == REPORT
    assert read["report"]["run_id"] == analysis.run_id
    assert listed["verdict"] == {"next_step": "try_live", "summary": REPORT["summary"]}
