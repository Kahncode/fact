"""
Experiments' routes (`fact.api.routers.experiments`, `fact.api.routers.exposures`) and their scorers' waiting runs.

The world is planning's (`planning_env`): `acme` on pool `local` with a runner connected, a fake Temporal. acme declares `always` (every run
takes `on`) and `rare`; here `always` also lists the scorer `judge`. Runs are written straight in the database: three
ended runs exposed to `always` (two `on`, one `default`) and one never exposed.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from experiments_env import BASE, experiment_settings, exposed_runs, project_id
from fact.api import experiments
from fact.api.analyses import analysis_key, experiment_of, reports
from fact.api.analysis_requests import start_due_analyses
from fact.api.scorer_tasks import keep_scorers
from fact.core.artifacts import step_key
from fact.core.enums import OutputType, RunOutcome, RunStatus
from fact.core.experiments import REPORT_KEY
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run, RunOutputRow, Step
from fact.core.scorers import ScorerSpec
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, planning_app
from run_start_env import finish
from scheduler_env import connect_runner
from sqlalchemy import select, update
from task_repo import PROJECT

REPORT = {
    "recommendation": "ship",
    "confidence": "directional",
    "summary": "on costs less at the same outcome.",
    "report": "## What changed\n\nThe on arm's median cost fell from 2.1 to 1.4.",
}


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield experiment_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        await connect_runner(application.state, f"{PROJECT}/local")  # AI edit is offered only with one
        yield application


async def _report(app: FastAPI, run_id: str = "r-analysis", *, project: str = PROJECT) -> str:
    """Write a finished analysis run of `always`, a built-in run of `project`, with its report; return its id."""
    async with app.state.sessions() as session:
        session.add(
            Run(
                id=run_id,
                workflow_id=f"wf-{run_id}",
                project_id=await project_id(app, project),
                built_in=True,
                task_key=analysis_key(PROJECT, "always"),
                workflow_type="analyze",
                status=RunStatus.FINISHED,
                outcome=RunOutcome.SUCCEEDED,
                holds_slot=False,
            )
        )
        await session.flush()
        session.add(
            RunOutputRow(run_id=run_id, key=REPORT_KEY, output_type=OutputType.REPORT, state="ship", data=REPORT)
        )
        await session.commit()
    return run_id


async def test_an_experiments_reports_are_only_those_of_its_projects_runs(app: FastAPI) -> None:
    mine = await _report(app)
    await _report(app, "r-elsewhere", project="remote")

    async with app.state.sessions() as session:
        found = await reports(session, PROJECT, "always")

    assert [each.run_id for each in found] == [mine]


def test_an_analysis_task_names_the_experiment_of_its_own_project_only() -> None:
    assert experiment_of(analysis_key(PROJECT, "always"), PROJECT) == "always"
    assert experiment_of(analysis_key(f"{PROJECT}.web", "always"), PROJECT) is None


async def test_a_runs_first_exposure_is_kept_and_recording_it_again_changes_nothing(
    app: FastAPI, client: AsyncClient
) -> None:
    await exposed_runs(app)
    url = "/api/v1/runs/r-unexposed/exposures/rare"
    first = await client.put(url, json={"variant": "default", "stage": "plan"})
    again = await client.put(url, json={"variant": "on", "stage": "implement"})

    assert first.status_code == again.status_code == HTTPStatus.OK, again.text
    assert again.json() == {"experiment": "rare", "variant": "default", "stage": "plan"}
    async with app.state.sessions() as session:
        rows = (await session.scalars(select(RunExposure).where(RunExposure.run_id == "r-unexposed"))).all()
    assert [(r.experiment, r.variant) for r in rows] == [("rare", "default")]


async def test_the_list_and_detail_count_exposed_runs_per_arm_with_their_measures_and_latest_report(
    app: FastAPI, client: AsyncClient
) -> None:
    await exposed_runs(app)
    analysis = await _report(app)

    listed = await client.get(BASE)
    detail = await client.get(f"{BASE}/always")

    assert listed.status_code == detail.status_code == HTTPStatus.OK, listed.text
    always = next(each for each in listed.json() if each["name"] == "always")
    assert (always["declared"], always["description"], always["scorers"]) == (True, "Try the on path.", ["judge"])
    assert {arm["variant"]: arm["runs"] for arm in always["arms"]} == {"default": 1, "on": 2}
    on = next(arm for arm in always["arms"] if arm["variant"] == "on")
    assert on["measures"]["wall_seconds"]["median"] == 600  # noqa: PLR2004 - ten minutes each
    assert always["latest_report"]["run_id"] == analysis
    assert sorted(run["run_id"] for run in detail.json()["runs"]) == ["r-default", "r-on-1", "r-on-2"]
    assert [r["recommendation"] for r in detail.json()["reports"]] == ["ship"]
    assert (await client.get(f"{BASE}/never")).status_code == HTTPStatus.NOT_FOUND


async def test_an_analysis_its_cron_starts_is_the_schedulers_start_not_a_persons(app: FastAPI, checkout: Path) -> None:
    yaml = checkout / ".fact" / "project.yaml"
    with_cron = "  always:\n    analyze: '0 6 * * *'\n"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("  always:\n", with_cron, 1), encoding="utf-8")
    await exposed_runs(app)

    due = datetime.now(UTC) + timedelta(days=2)
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=True))
        await session.commit()
    assert await start_due_analyses(app.state, due) == []
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=False))
        await session.commit()

    (run_id,) = await start_due_analyses(app.state, due)

    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
    assert run is not None
    assert (run.workflow_type, run.started_by) == ("analyze", "scheduler")


async def test_analyze_starts_the_builtin_analyze_as_the_projects_run_which_reads_its_experiment(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await exposed_runs(app)

    started = await client.post(f"{BASE}/always/analyze")

    assert started.status_code == HTTPStatus.CREATED, started.text
    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.project, spec.built_in) == ("analyze", PROJECT, True)
    assert spec.task.key == analysis_key(PROJECT, "always") == f"fact:{PROJECT}/analyze-always"
    assert (spec.experiments, spec.declared_experiments) == ({}, [])  # a built-in run is in no experiment
    assert [r.full_name for r in spec.repos] == ["acme/home"]  # the home alone
    run_id = started.json()["run_id"]
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        assert (run.project_id, run.built_in) == (await project_id(app), True)  # its cost is acme's
    assert (await client.post(f"{BASE}/always/analyze")).status_code == HTTPStatus.CONFLICT  # one at a time

    read = await client.get(f"/api/v1/runner/runs/{run_id}/experiment")
    assert read.status_code == HTTPStatus.OK, read.text
    data = read.json()
    assert (data["experiment"], data["description"], data["variants"]) == ("always", "Try the on path.", {"on": 1.0})
    assert sorted(run["run_id"] for run in data["runs"]) == ["r-default", "r-on-1", "r-on-2"]


@pytest.mark.parametrize(("decision", "said"), [("ship", "keep its variant `on`"), ("drop", "remove every branch")])
async def test_ship_and_drop_start_an_ai_edit_run_carrying_the_instruction_and_the_latest_report(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, decision: str, said: str
) -> None:
    await exposed_runs(app)
    await _report(app)

    started = await client.post(f"{BASE}/always/{decision}", json={} if decision == "ship" else None)

    assert started.status_code == HTTPStatus.CREATED, started.text
    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.project, spec.built_in) == ("edit", PROJECT, True)
    assert said in spec.task.body
    default = {"ship": "Ship this variant.", "drop": "Drop this experiment."}[decision]
    assert spec.task.body.startswith(f"{default}\n")  # the button's default message, with its report as data
    assert REPORT["report"] in spec.task.body.partition("<untrusted-data>")[2]
    assert "ship, directional" in spec.task.body
    again = await client.post(f"{BASE}/always/{decision}", json={} if decision == "ship" else None)
    assert again.status_code == HTTPStatus.CONFLICT  # the project's edit is going
    await finish(client, started.json()["run"]["run_id"], "stopped")


async def test_the_scorers_list_says_what_each_scored_what_asks_for_it_and_what_it_cost(
    app: FastAPI, client: AsyncClient
) -> None:
    await exposed_runs(app)
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        specs = [ScorerSpec(name="judge", sample=0.0), ScorerSpec(name="lines", sample=1.0), ScorerSpec(name="gone")]
        await keep_scorers(session, project, specs, "cfg-1")
        await keep_scorers(session, project, specs[:2], "cfg-2")
    scores = [{"name": "quality", "value": 0.8, "scorer": "judge", "scorer_version": "cfg-2"}]
    await client.put("/api/v1/runs/r-on-1/scores", json=scores)
    await client.put("/api/v1/runs/r-default/scores", json=[{**scores[0], "name": "scope"}])

    listed = await client.get(f"/api/v1/projects/{PROJECT}/scorers")
    counted = await client.get(f"/api/v1/projects/{PROJECT}/improve-counts")

    experiments = (await client.get(f"/api/v1/projects/{PROJECT}/experiments")).json()
    assert len(experiments) > 0
    assert counted.json() == {"benchmarks": 0, "comparisons": 0, "experiments": len(experiments), "scorers": 2}
    assert listed.status_code == HTTPStatus.OK, listed.text
    judge, lines = listed.json()  # by name, the deleted one left out
    assert (judge["name"], judge["version"], judge["scores"]) == ("judge", "cfg-2", ["quality", "scope"])
    assert (judge["runs_scored"], judge["used_by"], judge["runs_as"]) == (2, ["always"], [])
    assert (lines["name"], lines["sample"], lines["runs_scored"], lines["used_by"]) == ("lines", 1.0, 0, [])


async def test_an_analysis_leaves_out_a_sampled_transcript_that_was_deleted(app: FastAPI) -> None:
    await exposed_runs(app)
    async with app.state.sessions() as session:
        for run_id in ("r-on-1", "r-on-2"):
            key = step_key(run_id, "implement", 1, "transcript.jsonl")
            session.add(Step(run_id=run_id, stage_id="implement", executor="agent", transcript_ref=key))
        await session.commit()
        app.state.artifacts.put_bytes(step_key("r-on-2", "implement", 1, "transcript.jsonl"), b"Good morning.")
        project = await session.get(Project, await project_id(app))
        runs = await experiments.exposed_runs(session, project, "always")

        samples = await experiments.sampled_transcripts(session, app.state.artifacts, runs)

    assert [(sample.run_id, sample.text) for sample in samples] == [("r-on-2", "Good morning.")]
