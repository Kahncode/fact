"""
New project's onboarding: the project `onboarding`, its factory task and run, activating it, abandoning it.

Registering needs `admin` on the home, read from GitHub then; a factory admin registers on any and sees every repository.
"""

# ruff: noqa: F811 - fixtures imported from onboarding_env by name
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.api.mirror.store import find
from fact.api.pools import members
from fact.api.projects import registry
from fact.core.activity_contract import workflow_queue
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.models import Project, Run, RunOutputRow
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from onboarding_env import HOME, KEY, NAME, FakeHome, FakeTemporal, github, temporal  # noqa: F401 - fixtures
from run_start_env import Connection
from sqlalchemy import select
from task_repo import PROJECT_YAML


async def _create(client: AsyncClient) -> dict:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()


@pytest.mark.usefixtures("github")
async def test_a_new_project_is_onboarding_with_a_run_of_the_factory_projects_task(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    created = await _create(client)

    assert (created["status"], created["task_key"], created["start_error"]) == ("onboarding", KEY, None)
    assert [(r["full_name"], r["default_branch"]) for r in created["repositories"]] == [(HOME, "trunk")]
    ((queue, spec),) = temporal.started
    assert (queue, spec.project, spec.subject, spec.task.type) == (
        workflow_queue(FACTORY_PROJECT),
        FACTORY_PROJECT,
        NAME,
        "onboard",
    )
    assert [(r.full_name, r.default_branch) for r in spec.repos] == [(HOME, "trunk")]
    async with app.state.sessions() as session:
        run = await session.get(Run, created["run_id"])
        factory = await session.scalar(select(Project).where(Project.name == FACTORY_PROJECT))
        assert run is not None
        assert factory is not None
        assert (run.project_id, run.task_key) == (factory.id, KEY)  # its cost counts on the factory
    onboarding = (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()
    assert (onboarding["task"]["state"], onboarding["run"]["id"]) == ("open", created["run_id"])
    assert onboarding["choices"] == {"task_source": "github"}  # New project's default
    assert onboarding["connect_pool"] == "default"  # its home has no `.fact/project.yaml`: the scaffold's
    listed = {p["name"]: p["status"] for p in (await client.get("/api/v1/projects")).json()}
    assert listed[NAME] == "onboarding"
    detail = (await client.get(f"/api/v1/projects/{NAME}")).json()
    assert (detail["settings"], detail["settings_error"]) == (None, None)  # nothing of its `.fact/` is read


@pytest.mark.usefixtures("github")
async def test_a_start_that_fails_keeps_the_project_and_restart_starts_it(app: FastAPI, client: AsyncClient) -> None:
    created = await _create(client)  # no Temporal in tests

    assert created["run_id"] is None
    assert "Temporal" in created["start_error"]
    fake = FakeTemporal()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    restarted = await client.post("/api/v1/runs", json={"task_key": KEY})
    assert restarted.status_code == HTTPStatus.CREATED, restarted.text
    assert [spec.subject for _, spec in fake.started] == [NAME]


@pytest.mark.usefixtures("github", "temporal")
async def test_while_the_factory_is_halted_onboarding_and_its_restart_are_refused(client: AsyncClient) -> None:
    assert (await client.put("/api/v1/admin/halt", json={"reason": "an incident"})).status_code == HTTPStatus.OK

    created = await _create(client)
    restarted = await client.post(f"/api/v1/projects/{NAME}/onboarding/restart")

    assert (created["run_id"], created["status"]) == (None, "onboarding")  # the project stays, for Restart
    assert "the factory is halted since" in created["start_error"]
    assert restarted.status_code == HTTPStatus.CONFLICT, restarted.text
    assert "an incident" in restarted.json()["detail"]


@pytest.mark.usefixtures("github", "temporal")
async def test_nothing_reads_an_onboarding_project_until_it_is_activated(
    app: FastAPI, client: AsyncClient, settings: Settings, github: FakeHome
) -> None:
    await _create(client)
    async with app.state.sessions() as session:  # a runner of the pool it will run on, `local` (PROJECT_YAML)
        token = (await pool_tokens.create(session, f"{NAME}/local", "pc")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}

    async def readers() -> list[set[str]]:
        async with app.state.sessions() as session:
            scheduled = {m.project for m in await members(settings, session)}
        listed = (await client.get("/api/v1/runner/projects", headers=runner)).json()
        assert NAME in {p["name"] for p in listed}  # `fact runner join` takes its pool's token from the start
        runners = {p["name"] for p in listed if p["status"] == "active"}  # what a runner loads
        return [{r.name for r in await registry(app.state.sessions)}, scheduled, runners]

    assert all(NAME not in names for names in await readers())  # the task sync, the scheduler, the runners
    assert (await client.post(f"/api/v1/projects/{NAME}/activate")).status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    github.project_yaml = PROJECT_YAML  # the onboarding PR merged
    activated = await client.post(f"/api/v1/projects/{NAME}/activate")

    assert activated.status_code == HTTPStatus.OK, activated.text
    assert activated.json()["status"] == "active"
    assert [(r["full_name"], r["role"]) for r in activated.json()["repositories"]] == [(HOME, "backend")]
    assert all(NAME in names for names in await readers())


async def test_abandon_stops_the_run_closes_its_pr_and_task_and_frees_the_name(
    app: FastAPI, client: AsyncClient, github: FakeHome, temporal: FakeTemporal
) -> None:
    created = await _create(client)
    pr = {"repo": HOME, "number": 3, "url": f"https://github.com/{HOME}/pull/3"}
    async with app.state.sessions() as session:
        session.add(
            RunOutputRow(
                run_id=created["run_id"], key="change_set", output_type="change_set", state="open", data={"prs": [pr]}
            )
        )
        await session.commit()

    abandoned = await client.post(f"/api/v1/projects/{NAME}/abandon", json={"close_pr": True})

    assert abandoned.status_code == HTTPStatus.OK, abandoned.text
    assert abandoned.json() == {
        "task_key": KEY,
        "stopped_run": created["run_id"],
        "closed_prs": [pr["url"]],
        "pr_errors": [],
    }
    assert (temporal.terminated, github.closed) == ([f"run-fact-_factory-onboard-{NAME}-1"], ["3"])
    async with app.state.sessions() as session:
        run = await session.get(Run, created["run_id"])
        assert run is not None
        assert (run.status, run.outcome) == ("finished", "stopped")
        assert await session.scalar(select(Project).where(Project.name == NAME)) is None
        task = await find(session, KEY)
        assert task is not None
        assert (task.state, task.close_reason) == ("closed", "not_planned")

    again = await _create(client)

    assert again["run_id"] is not None
    assert (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()["task"]["state"] == "open"
