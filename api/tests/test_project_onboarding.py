"""
Setting up a new project: its setup task and run, going live once its home holds a valid `.fact/`, abandoning it.

The setup is the project's AI edit on the factory's `onboard` workflow (`test_ai_edit.py` covers an edit's own states).
"""

# ruff: noqa: F811 - fixtures imported from onboarding_env by name
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.api.mirror.store import find
from fact.api.onboarding_activation import activate_waiting
from fact.api.pools import members
from fact.api.projects import registry
from fact.api.webhooks.dispatch import handle
from fact.core.activity_contract import workflow_queue
from fact.core.enums import ChangeSetState, OutputType
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.models import Project, Run, RunOutputRow
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from onboarding_env import HOME, KEY, NAME, FakeHome, FakeTemporal, github, temporal  # noqa: F401 - fixtures
from run_start_env import Connection
from sqlalchemy import select
from task_repo import PROJECT_YAML, TASK_REPO

EDIT = f"/api/v1/projects/{NAME}/edit"
PR = {"repo": HOME, "number": 3, "url": f"https://github.com/{HOME}/pull/3"}


async def _create(client: AsyncClient) -> dict:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()


async def _status(client: AsyncClient) -> str:
    return (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()["status"]


async def _open_pr(app: FastAPI, run_id: str) -> None:
    async with app.state.sessions() as session:
        state, change_set = ChangeSetState.OPEN, OutputType.CHANGE_SET
        session.add(
            RunOutputRow(run_id=run_id, key=CHANGE_SET_KEY, output_type=change_set, state=state, data={"prs": [PR]})
        )
        await session.commit()


@pytest.mark.usefixtures("github")
async def test_a_new_project_is_set_up_by_a_session_of_the_factorys_own(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    created = await _create(client)

    assert (created["status"], created["task_key"], created["start_error"]) == ("onboarding", KEY, None)
    assert [(r["full_name"], r["default_branch"]) for r in created["repositories"]] == [(HOME, "trunk")]
    ((queue, spec),) = temporal.started
    assert temporal.types == ["onboard"]
    assert (queue, spec.project, spec.built_in) == (workflow_queue(FACTORY_PROJECT), FACTORY_PROJECT, False)
    assert spec.onboarding_choices == {"task_source": "github", "project": NAME}  # the project it sets up
    assert spec.runner_pool.startswith(f"{FACTORY_PROJECT}/")  # the project has no runner yet
    assert [(r.full_name, r.default_branch) for r in spec.repos] == [(HOME, "trunk")]
    async with app.state.sessions() as session:
        run = await session.get(Run, created["run_id"])
        factory = await session.scalar(select(Project).where(Project.name == FACTORY_PROJECT))
        assert run is not None
        assert factory is not None
        assert run.project_id == factory.id  # its cost counts on the factory
    edit = (await client.get(EDIT)).json()  # what its page shows
    assert (edit["state"], edit["key"], edit["run_id"]) == ("running", KEY, created["run_id"])
    onboarding = (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()
    assert onboarding == {"project": NAME, "status": "onboarding", "config_problem": None}
    detail = (await client.get(f"/api/v1/projects/{NAME}")).json()
    assert (detail["settings"], detail["settings_error"]) == (None, None)  # nothing of its `.fact/` is read


OWN_TASKS_YAML = PROJECT_YAML.replace(f"task_source:\n  type: github\n  repo: {TASK_REPO}\n", "")


@pytest.mark.parametrize(("yaml", "first_sync"), [(PROJECT_YAML, True), (OWN_TASKS_YAML, False)])
async def test_a_home_set_up_already_makes_the_project_live_with_no_session(
    client: AsyncClient, github: FakeHome, temporal: FakeTemporal, *, yaml: str, first_sync: bool
) -> None:
    github.project_yaml = yaml

    created = await _create(client)

    assert (created["status"], created["task_key"], created["run_id"]) == ("active", None, None)
    assert temporal.started == []
    # its GitHub issues are asked for in the transaction that made it live; fact's own tasks need no first sync
    assert (await client.get(f"/api/v1/projects/{NAME}")).json()["first_sync_requested"] is first_sync


@pytest.mark.usefixtures("temporal")
@pytest.mark.parametrize(
    ("home", "says"),
    [
        ({"archived": True}, "is archived"),
        ({"granted": {"contents": "read", "pull_requests": "write"}}, "grant it contents: write"),
    ],
)
async def test_a_home_fact_cannot_work_on_is_refused_before_anything_is_created(
    client: AsyncClient, github: FakeHome, home: dict, says: str
) -> None:
    for name, value in home.items():
        setattr(github, name, value)

    refused = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert says in refused.json()["detail"]
    assert NAME not in {p["name"] for p in (await client.get("/api/v1/projects")).json()}


@pytest.mark.usefixtures("temporal")
async def test_the_factory_s_own_repository_can_be_a_project_s_home(
    app: FastAPI, client: AsyncClient, github: FakeHome
) -> None:
    github.project_yaml = PROJECT_YAML
    async with app.state.sessions() as session:
        factory = await session.scalar(select(Project).where(Project.name == FACTORY_PROJECT))
        factory.home_repo = HOME
        await session.commit()

    async def taken_by() -> str | None:
        listed = (await client.get("/api/v1/github/repositories")).json()["repositories"]
        return next(r["project"] for r in listed if r["full_name"] == HOME)

    assert await taken_by() is None
    assert (await _create(client))["status"] == "active"
    assert await taken_by() == NAME


@pytest.mark.usefixtures("github", "temporal")
async def test_a_home_another_project_has_is_refused(client: AsyncClient) -> None:
    await _create(client)

    again = await client.post("/api/v1/projects", json={"name": "other", "home": HOME.upper()})

    assert again.status_code == HTTPStatus.CONFLICT
    assert f"Project {NAME} has" in again.json()["detail"]


@pytest.mark.usefixtures("github")
async def test_a_start_that_fails_keeps_the_setup_task_which_the_page_starts_again(
    app: FastAPI, client: AsyncClient
) -> None:
    created = await _create(client)  # no Temporal in tests
    failed = await client.post(EDIT, json={})

    assert created["run_id"] is None
    assert "Temporal" in created["start_error"]
    assert failed.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
    fake = FakeTemporal()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    started = await client.post(EDIT, json={})
    assert started.status_code == HTTPStatus.CREATED, started.text
    assert started.json()["key"] == KEY
    assert fake.types == ["onboard"]


@pytest.mark.usefixtures("github", "temporal")
async def test_while_the_factory_is_halted_a_setup_does_not_start(client: AsyncClient) -> None:
    assert (await client.put("/api/v1/admin/halt", json={"reason": "an incident"})).status_code == HTTPStatus.OK

    created = await _create(client)

    assert (created["run_id"], created["status"]) == (None, "onboarding")  # the project stays, to start later
    assert "the factory is halted since" in created["start_error"]


@pytest.mark.usefixtures("temporal")
async def test_nothing_reads_an_onboarding_project_until_its_home_holds_a_valid_config(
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
        runners = {p["name"] for p in listed if p["status"] == "active"}  # what a runner loads
        return [{r.name for r in await registry(app.state.sessions)}, scheduled, runners]

    assert await activate_waiting(app.state) == []  # none yet
    github.project_yaml = PROJECT_YAML + "unknown_key: 1\n"  # merged, but it does not load
    assert await activate_waiting(app.state) == []
    problem = (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()["config_problem"]
    assert "unknown_key" in problem  # its page says why it is not live
    assert all(NAME not in names for names in await readers())  # the task sync, the scheduler, the runners

    github.project_yaml = PROJECT_YAML

    assert await activate_waiting(app.state) == [NAME]
    assert all(NAME in names for names in await readers())
    detail = (await client.get(f"/api/v1/projects/{NAME}")).json()
    assert [(r["full_name"], r["role"]) for r in detail["repositories"]] == [(HOME, "backend")]


@pytest.mark.usefixtures("temporal")
async def test_a_push_to_the_homes_default_branch_makes_the_project_live_at_once(
    app: FastAPI, client: AsyncClient, github: FakeHome
) -> None:
    await _create(client)
    github.project_yaml = PROJECT_YAML  # merged, whoever wrote it
    repository = {"full_name": HOME, "default_branch": "trunk"}
    push = {"after": "a" * 40, "head_commit": {"id": "a" * 40}, "repository": repository}

    await handle(app.state, "d-1", "push", {**push, "ref": "refs/heads/other"})
    other = await _status(client)
    await handle(app.state, "d-2", "push", {**push, "ref": "refs/heads/trunk"})

    assert (other, await _status(client)) == ("onboarding", "active")
    setup = (await client.get(EDIT, params={"key": KEY})).json()  # its chat's own page, now that the project is live
    assert setup["key"] == KEY
    assert (await client.get(EDIT)).json()["state"] == "none"  # it is no edit of the project's own


async def test_abandon_stops_the_run_closes_its_pr_and_task_and_frees_the_name(
    app: FastAPI, client: AsyncClient, github: FakeHome, temporal: FakeTemporal
) -> None:
    created = await _create(client)
    await _open_pr(app, created["run_id"])

    abandoned = await client.post(f"/api/v1/projects/{NAME}/abandon", json={"close_pr": True})

    assert abandoned.status_code == HTTPStatus.OK, abandoned.text
    assert abandoned.json() == {
        "task_key": KEY,
        "stopped_run": created["run_id"],
        "closed_prs": [PR["url"]],
        "pr_errors": [],
    }
    assert (temporal.terminated, github.closed) == (["run-fact-_factory-edit-1-1"], ["3"])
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
    assert again["task_key"] != KEY  # a setup of its own, on a branch of its own
