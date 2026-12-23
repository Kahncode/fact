"""
GitHub for runners: a token narrowed to the run's repositories, only for an active run of the caller's pool.

Project `fact` of the test settings names pool `docker` and repository `Kahncode/fact` in its `.fact/project.yaml`.
"""

from datetime import timedelta
from http import HTTPStatus

import pytest
from fact.api.internal_tasks import create_internal_task
from fact.api.project_home import HomeAccessError, HomeConfigError, HomeError
from fact.api.routers import runner_github
from fact.core.enums import ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.model_columns import utcnow
from fact.core.models import Project, Repository, Run
from fact.core.onboarding import ONBOARDED_PROJECT
from fact.core.prepared_session_models import PreparedSession
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fastapi import FastAPI
from httpx import AsyncClient
from runner_github_env import REPO, T0, TOKEN, FakeApp, runner_headers
from sqlalchemy import update


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)
    return app


async def _run(client: AsyncClient) -> str:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


def _url(run_id: str) -> str:
    return f"/api/v1/runner/runs/{run_id}/github-token"


async def test_a_runner_of_the_runs_pool_gets_a_read_or_a_push_token(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    run_id, own = await _run(client), await runner_headers(app, "fact/docker")
    read = await client.post(_url(run_id), json={"access": "read", "repositories": [REPO]}, headers=own)
    write = await client.post(_url(run_id), json={"access": "write", "repositories": [REPO]}, headers=own)
    assert read.status_code == write.status_code == HTTPStatus.OK, read.text
    assert read.json()["token"] == TOKEN
    assert fake.minted == [
        ([REPO], {"contents": "read"}),
        ([REPO], {"contents": "write", "workflows": "write"}),
    ]
    assert fake.fresh == [False, True]  # the push's token is its own: the runner revokes it when the push ends
    identity = await client.get("/api/v1/runner/github-identity", headers=own)
    assert identity.json() == {"name": "fact[bot]", "email": "7+fact[bot]@users.noreply.github.com"}


async def test_refused_for_another_pools_run_an_ended_run_and_another_repository(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    run_id, own, other = (
        await _run(client),
        await runner_headers(app, "fact/docker"),
        await runner_headers(app, "_factory/local"),
    )
    body = {"access": "write", "repositories": [REPO]}
    assert (await client.post(_url(run_id), json=body, headers=other)).status_code == HTTPStatus.FORBIDDEN
    elsewhere = {"access": "read", "repositories": [REPO, "Kahncode/elsewhere"]}
    assert (await client.post(_url(run_id), json=elsewhere, headers=own)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.post(_url("nope"), json=body, headers=own)).status_code == HTTPStatus.NOT_FOUND
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": T0.isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK
    assert (await client.post(_url(run_id), json=body, headers=own)).status_code == HTTPStatus.CONFLICT
    assert fake.minted == []


async def test_a_permission_the_app_lacks_refuses_only_the_access_that_needs_it(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeApp(ungranted=frozenset({"actions:write"}))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    run_id, own = await _run(client), await runner_headers(app, "fact/docker")
    rerun = await client.post(_url(run_id), json={"access": "rerun", "repositories": [REPO]}, headers=own)
    control = await client.post(_url(run_id), json={"access": "control", "repositories": [REPO]}, headers=own)
    assert rerun.status_code == HTTPStatus.FORBIDDEN  # refused for good: the worker asks a person, never retries
    assert "actions" in rerun.json()["detail"]
    assert control.status_code == HTTPStatus.OK


async def test_without_the_app_the_api_says_so(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured(_settings: object = None) -> None:
        msg = "GitHub App not configured"
        raise GitHubAppConfigError(msg)

    monkeypatch.setattr(github_app, "shared_app", unconfigured)
    run_id, own = await _run(client), await runner_headers(app, "fact/docker")
    answer = await client.post(_url(run_id), json={"access": "read", "repositories": [REPO]}, headers=own)
    assert answer.status_code == HTTPStatus.SERVICE_UNAVAILABLE


async def _setup_task(app: FastAPI, project: str) -> str:
    """Add a setup task of the factory's onboarding `project`, named in its stored choices; return its key."""
    async with app.state.sessions() as session:
        task = await create_internal_task(
            session, FACTORY_PROJECT, f"onboard-{project}", title="t", body="", work_type="chore", workflow="onboard"
        )
        task.onboarding_choices = {ONBOARDED_PROJECT: project}
        await session.commit()
        return task.key


async def test_a_setup_run_gets_the_repositories_of_the_project_it_onboards(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    """The factory project has no repositories: a setup run's workspace is the onboarded project's."""
    key = await _setup_task(app, "fact")
    body = {"workflow_id": "wf-2", "project": FACTORY_PROJECT, "task_key": key, "workflow_type": "onboard"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]

    read = {"access": "read", "repositories": [REPO]}
    granted = await client.post(
        _url(run_id), json=read, headers=await runner_headers(app, "_factory/local")
    )  # the factory pool

    assert granted.status_code == HTTPStatus.OK, granted.text
    assert fake.minted == [([REPO], {"contents": "read"})]


async def test_a_repository_no_admin_has_confirmed_gets_no_token(
    app: FastAPI, client: AsyncClient, fake: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its config names all three and the API recorded two: only the home and the confirmed one get a token."""
    home, confirmed, waiting, unrecorded = "o/widgets", "o/widgets-api", "other/repo", "other/unrecorded"
    async with app.state.sessions() as session:
        project = Project(name="widgets", home_repo=home, status=ProjectStatus.ACTIVE)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name=confirmed, confirmed_at=T0))
        session.add(Repository(project_id=project.id, full_name=waiting))
        await session.commit()
    names = (home, confirmed, waiting, unrecorded)
    listed = ProjectConfig.model_construct(repositories=[RepositoryConfig(full_name=n, role="code") for n in names])

    async def config(_settings: object, _ref: object) -> ProjectConfig:
        return listed

    monkeypatch.setattr(runner_github, "project_config", config)
    body = {"workflow_id": "wf-3", "project": "widgets", "task_key": "M1-04", "workflow_type": "task"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]

    granted = await client.post(_url(run_id), json={"access": "write", "repositories": [home, confirmed]})
    refused = [
        await client.post(_url(run_id), json={"access": "read", "repositories": [name]})
        for name in (waiting, unrecorded)
    ]

    assert granted.status_code == HTTPStatus.OK, granted.text
    assert [r.status_code for r in refused] == [HTTPStatus.FORBIDDEN, HTTPStatus.FORBIDDEN]
    assert waiting in refused[0].json()["detail"]
    assert fake.minted == [([home, confirmed], {"contents": "write", "workflows": "write"})]


@pytest.mark.parametrize(
    ("owner", "error", "repository", "status"),
    [
        (FACTORY_PROJECT, HomeConfigError, "o/broken", HTTPStatus.OK),  # a setup writes the file that is wrong
        ("edit", HomeConfigError, "o/broken", HTTPStatus.OK),  # AI edit, a built-in run of the project, too
        (FACTORY_PROJECT, HomeConfigError, "o/listed", HTTPStatus.FORBIDDEN),  # nothing but the home
        ("edit", HomeConfigError, "o/listed", HTTPStatus.FORBIDDEN),
        (FACTORY_PROJECT, HomeAccessError, "o/broken", HTTPStatus.SERVICE_UNAVAILABLE),  # GitHub failed: retried
        ("broken", HomeConfigError, "o/broken", HTTPStatus.SERVICE_UNAVAILABLE),  # its own runs need its config
    ],
)
async def test_without_a_readable_config_only_a_setup_or_ai_edit_gets_a_token_for_the_home_alone(  # noqa: PLR0913, PLR0917
    app: FastAPI,
    client: AsyncClient,
    fake: FakeApp,
    monkeypatch: pytest.MonkeyPatch,
    owner: str,
    error: type[HomeError],
    repository: str,
    status: HTTPStatus,
) -> None:
    async with app.state.sessions() as session:
        project = Project(name="broken", home_repo="o/broken", status=ProjectStatus.ONBOARDING)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name="o/listed", confirmed_at=T0))
        await session.commit()
    setup = await _setup_task(app, "broken")

    async def config(_settings: object, _ref: object) -> ProjectConfig:
        msg = ".fact/project.yaml"
        raise error(msg)

    monkeypatch.setattr(runner_github, "project_config", config)
    key = {FACTORY_PROJECT: setup, "edit": "fact:broken/edit-1"}.get(owner, "M1-05")
    project = FACTORY_PROJECT if owner == FACTORY_PROJECT else "broken"
    body = {"workflow_id": "wf-4", "project": project, "task_key": key, "workflow_type": "onboard"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    async with app.state.sessions() as session:
        await session.execute(update(Run).where(Run.id == run_id).values(built_in=owner == "edit"))
        await session.commit()

    # the push asks the same way as the clone
    answer = await client.post(_url(run_id), json={"access": "write", "repositories": [repository]})

    assert answer.status_code == status, answer.text
    assert [repositories for repositories, _ in fake.minted] == ([[repository]] if status == HTTPStatus.OK else [])


async def test_a_prepared_chat_gets_a_read_token_for_its_pool_while_it_may_be_taken(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    async with app.state.sessions() as session:
        row = PreparedSession(run_id="prep1", project="fact", user_id=1, workflow="plan", created_at=utcnow())
        session.add(row)
        await session.commit()
    own, other = await runner_headers(app, "fact/docker"), await runner_headers(app, "_factory/local")
    read = {"access": "read", "repositories": [REPO]}

    assert (await client.post(_url("prep1"), json=read, headers=own)).status_code == HTTPStatus.OK
    assert (await client.post(_url("prep1"), json=read, headers=other)).status_code == HTTPStatus.FORBIDDEN
    write = {"access": "write", "repositories": [REPO]}
    assert (await client.post(_url("prep1"), json=write, headers=own)).status_code == HTTPStatus.CONFLICT
    async with app.state.sessions() as session:
        await session.execute(update(PreparedSession).values(created_at=utcnow() - timedelta(hours=1)))
        await session.commit()
    assert (await client.post(_url("prep1"), json=read, headers=own)).status_code == HTTPStatus.CONFLICT
    assert fake.minted == [([REPO], {"contents": "read"})]
