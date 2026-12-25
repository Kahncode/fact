"""
Run on a task (`fact.api.routers.experiment_runs`) and fact's restarts of a forced run (`fact.api.forced_starts`).

The world is `POST /runs`'s (`run_start_env`): acme declares `always` (every run takes `on`) and `rare` (one run in a
trillion takes `on`), so a run with `rare` `on` had it forced. #10 is an open issue not marked ready.
"""

# ruff: noqa: F811 - fixtures imported from run_start_env by name

from http import HTTPStatus

from fact.core.enums import RunOutcome, RunStatus
from fact.core.experiments import variant_of
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from run_start_env import Connection, FailingClient, app, finish, settings, start  # noqa: F401 - fixtures
from sqlalchemy import select
from task_repo import PROJECT

BASE = f"/api/v1/projects/{PROJECT}/experiments"
NOT_READY = "gh:acme/app#10"


async def test_a_forced_run_keeps_its_variant_through_a_restart_and_the_next_start_is_assigned_afresh(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    acme_github.add(10)  # open, not marked ready: the scheduler never starts it
    app.state.temporal = Connection(fake := FailingClient())  # type: ignore[arg-type]

    started = await client.post(f"{BASE}/rare/runs", json={"task_key": NOT_READY, "variant": "on"})

    assert started.status_code == HTTPStatus.CREATED, started.text
    forced_id = started.json()["run_id"]
    assert (variant_of(fake.inputs[-1].experiments, "rare"), variant_of(fake.inputs[-1].experiments, "always")) == (
        "on",  # forced
        "on",  # assigned by its probability, as for any run
    )
    async with app.state.sessions() as session:
        run = await session.get(Run, forced_id)
        assert run is not None
        assert (run.forced_experiment, run.forced_variant) == ("rare", "on")
    await finish(client, forced_id, "failed")

    restarted = await start(client, task_key=NOT_READY, restart_of=forced_id)  # a lost run's, an upgrade's
    assert restarted.status_code == HTTPStatus.CREATED, restarted.text
    assert variant_of(fake.inputs[-1].experiments, "rare") == "on"
    await finish(client, restarted.json()["run_id"], "failed")

    acme_github.issues[10].labels = ["fact:ready"]  # Run now takes a ready task
    again = await start(client, task_key=NOT_READY)  # any other start: assigned by the probabilities
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert variant_of(fake.inputs[-1].experiments, "rare") == "default"
    async with app.state.sessions() as session:
        run = await session.get(Run, again.json()["run_id"])
        assert run is not None
        assert (run.forced_experiment, run.forced_variant) == (None, None)


async def test_a_restart_of_a_variant_the_project_no_longer_declares_is_assigned_as_usual(
    app: FastAPI, client: AsyncClient
) -> None:
    app.state.temporal = Connection(fake := FailingClient())  # type: ignore[arg-type]
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert project_id is not None
        session.add(
            Run(
                id="r-gone",
                workflow_id="run-gh-acme-app-4-1",
                project_id=project_id,
                task_key="gh:acme/app#4",
                workflow_type="standard",
                status=RunStatus.FINISHED,
                outcome=RunOutcome.STOPPED,
                forced_experiment="gone",
                forced_variant="on",
                holds_slot=False,
            )
        )
        await session.commit()

    restarted = await start(client, task_key="gh:acme/app#4", restart_of="r-gone")

    assert restarted.status_code == HTTPStatus.CREATED, restarted.text
    assert "gone" not in fake.inputs[-1].experiments
    async with app.state.sessions() as session:
        run = await session.get(Run, restarted.json()["run_id"])
        assert run is not None
        assert run.forced_experiment is None


async def test_run_on_a_task_refuses_an_unknown_experiment_or_variant_and_keeps_the_starts_refusals(
    app: FastAPI, client: AsyncClient
) -> None:
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]

    unknown = await client.post(f"{BASE}/never/runs", json={"task_key": "gh:acme/app#4", "variant": "on"})
    no_variant = await client.post(f"{BASE}/rare/runs", json={"task_key": "gh:acme/app#4", "variant": "off"})
    waiting = await client.post(f"{BASE}/rare/runs", json={"task_key": "gh:acme/app#7", "variant": "on"})

    assert unknown.status_code == HTTPStatus.NOT_FOUND, unknown.text
    assert no_variant.status_code == HTTPStatus.UNPROCESSABLE_CONTENT, no_variant.text
    assert waiting.status_code == HTTPStatus.CONFLICT, waiting.text
    assert waiting.json()["detail"]["missing_deps"] == ["gh:acme/app#6"]
    assert (await client.get("/api/v1/runs")).json() == []


async def test_forced_runs_are_left_out_of_the_arms_and_listed_apart_running_ones_included(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    acme_github.add(10)
    app.state.temporal = Connection(FailingClient())  # type: ignore[arg-type]
    forced = (await client.post(f"{BASE}/rare/runs", json={"task_key": NOT_READY, "variant": "on"})).json()["run_id"]
    going = (await client.post(f"{BASE}/rare/runs", json={"task_key": "gh:acme/app#5", "variant": "on"})).json()
    assigned = (await start(client, task_key="gh:acme/app#4")).json()["run_id"]
    for run_id, variant in ((forced, "on"), (assigned, "default")):
        exposure = {"variant": variant, "stage": "implement"}
        assert (await client.put(f"/api/v1/runs/{run_id}/exposures/rare", json=exposure)).status_code == HTTPStatus.OK
        ended = {
            "status": "finished",
            "outcome": "failed",
            "started_at": "2026-11-01T00:00Z",
            "ended_at": "2026-11-01T01:00Z",
        }
        assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK
    await client.put(f"/api/v1/runs/{forced}/scores", json=[{"name": "quality", "value": 0.4, "scorer": "judge"}])

    detail = (await client.get(f"{BASE}/rare")).json()

    assert {arm["variant"]: arm["runs"] for arm in detail["arms"]} == {"default": 1, "on": 0}
    assert [run["run_id"] for run in detail["runs"]] == [assigned]
    listed = {
        run["run_id"]: (run["status"], run["outcome"], run["reached"], run["scores"]) for run in detail["forced_runs"]
    }
    assert listed == {
        forced: ("finished", "failed", True, {"quality": 0.4}),
        going["run_id"]: ("queued", None, False, {}),  # not at the experiment's code yet
    }


async def test_a_built_in_run_records_no_exposure(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session:  # an AI edit's run: a built-in workflow is in no experiment
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        run = Run(workflow_id="wf-edit", project_id=project.id, task_key=f"fact:{PROJECT}/edit-1", workflow_type="edit")
        run.built_in = True
        session.add(run)
        await session.commit()
        run_id = run.id

    exposure = {"variant": "on", "stage": "implement"}
    recorded = await client.put(f"/api/v1/runs/{run_id}/exposures/always", json=exposure)

    assert recorded.status_code == HTTPStatus.CONFLICT, recorded.text
    async with app.state.sessions() as session:
        assert await session.scalar(select(RunExposure).where(RunExposure.run_id == run_id)) is None
