"""
A new project: nothing runs for it, its page's prompt facts, going live once its home holds a valid `.fact/`, abandoning.

Its setup is the person's own agent, from the prompt its page gives (`docs/spec/onboarding.md`).
"""

# ruff: noqa: F811 - fixtures imported from onboarding_env by name
from http import HTTPStatus

import pytest
import yaml
from fact.api.auth import pool_tokens
from fact.api.onboarding_activation import activate_waiting
from fact.api.pools import members
from fact.api.projects import registry
from fact.api.webhooks.dispatch import handle
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.version import VERSION
from fastapi import FastAPI
from httpx import AsyncClient
from onboarding_env import HOME, NAME, FakeHome, FakeTemporal, github, temporal  # noqa: F401 - fixtures
from sqlalchemy import select
from task_repo import PROJECT_YAML, TASK_REPO

ONBOARDING = f"/api/v1/projects/{NAME}/onboarding"
SHA = "c" * 40


async def _create(client: AsyncClient, choices: dict | None = None) -> dict:
    body = {"name": NAME, "home": HOME, **({"choices": choices} if choices is not None else {})}
    created = await client.post("/api/v1/projects", json=body)
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()


async def _status(client: AsyncClient) -> str:
    return (await client.get(ONBOARDING)).json()["status"]


@pytest.mark.usefixtures("github")
async def test_a_new_project_starts_no_run_and_its_page_gives_what_the_prompt_is_written_from(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    app.state.factory_version = (SHA, VERSION)
    ui = app.state.settings.ui.model_copy(update={"url": "https://factory.test/"})
    app.state.settings = app.state.settings.model_copy(update={"ui": ui})

    created = await _create(client, {"task_source": "internal"})
    onboarding = (await client.get(ONBOARDING)).json()

    assert created["status"] == "onboarding"
    assert temporal.started == []
    assert (onboarding["home"], onboarding["default_branch"], onboarding["config_problem"]) == (HOME, "trunk", None)
    assert (onboarding["fact_version"], onboarding["runner_pool"]) == (VERSION, "default")
    docs = onboarding["docs_url"]
    assert docs.startswith(f"https://factory.test/docs/agents/{VERSION}")  # the factory's own copy
    links = [docs, *(docs + page for page in onboarding["docs_pages"])]
    assert {(await client.get(link.removeprefix("https://factory.test"))).status_code for link in links} == {200}
    assert f"fact@{SHA}#subdirectory=sdk" in onboarding["check_command"]
    files = {f["path"]: f["content"] for f in onboarding["starter_files"]}
    assert set(files) == {".fact/project.yaml", ".fact/repo.yaml"}
    starter = yaml.safe_load(files[".fact/project.yaml"])
    assert (starter["name"], starter["extends"], [p["name"] for p in starter["pools"]]) == (NAME, "stock", ["default"])
    assert starter["fact"] == ">=" + VERSION.rsplit(".", 1)[0]  # a minimum alone, so a new minor asks nothing of it
    assert starter["repositories"][0]["default_branch"] == "trunk"
    assert "task_source" not in starter  # fact's own tasks, as New project chose
    detail = (await client.get(f"/api/v1/projects/{NAME}")).json()
    assert (detail["settings"], detail["settings_error"]) == (None, None)  # nothing of its `.fact/` is read


OWN_TASKS_YAML = PROJECT_YAML.replace(f"task_source:\n  type: github\n  repo: {TASK_REPO}\n", "")


@pytest.mark.parametrize(("yaml", "first_sync"), [(PROJECT_YAML, True), (OWN_TASKS_YAML, False)])
async def test_a_home_set_up_already_makes_the_project_live_with_no_session(
    client: AsyncClient, github: FakeHome, temporal: FakeTemporal, *, yaml: str, first_sync: bool
) -> None:
    github.project_yaml = yaml

    created = await _create(client)

    assert created["status"] == "active"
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


@pytest.mark.usefixtures("temporal")
async def test_check_again_reads_the_home_and_says_what_is_wrong_until_its_file_reads(
    client: AsyncClient, github: FakeHome
) -> None:
    await _create(client)
    github.project_yaml = "name: [broken\n"

    broken = (await client.post(f"{ONBOARDING}/check")).json()
    github.project_yaml = PROJECT_YAML
    fixed = (await client.post(f"{ONBOARDING}/check")).json()

    assert (broken["status"], bool(broken["config_problem"])) == ("onboarding", True)
    assert (fixed["status"], fixed["config_problem"]) == ("active", None)


@pytest.mark.usefixtures("temporal")
async def test_a_home_github_fails_to_give_is_no_problem_of_its_config(client: AsyncClient, github: FakeHome) -> None:
    await _create(client)
    github.project_yaml_down = True

    onboarding = (await client.get(ONBOARDING)).json()

    assert (onboarding["status"], onboarding["config_problem"]) == ("onboarding", None)
    assert HOME in onboarding["access_problem"]


@pytest.mark.usefixtures("github", "temporal")
async def test_abandon_deletes_the_onboarding_project_and_frees_its_name(app: FastAPI, client: AsyncClient) -> None:
    await _create(client)

    deleted = await client.request("DELETE", f"/api/v1/projects/{NAME}", json={"name": NAME})

    assert deleted.status_code == HTTPStatus.NO_CONTENT, deleted.text
    async with app.state.sessions() as session:
        assert await session.scalar(select(Project).where(Project.name == NAME)) is None
    assert (await _create(client))["status"] == "onboarding"
