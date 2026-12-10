"""
GitHub for runners: a token narrowed to the run's repositories, only for an active run of the caller's pool.

Project `fact` of the test settings names pool `docker` and repository `Kahncode/fact` in its `.fact/project.yaml`.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.api.internal_tasks import create_internal_task
from fact.api.routers import runner_github
from fact.core.enums import ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import BotIdentity, GitHubAppConfigError, Installation, InstallationToken
from fact.core.github import app as github_app
from fact.core.models import Project, Repository
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fastapi import FastAPI
from httpx import AsyncClient

REPO = "Kahncode/fact"
TOKEN = "ghs_api_minted_31"  # noqa: S105 - fake
T0 = datetime(2026, 1, 1, tzinfo=UTC)


class FakeApp:
    def __init__(self) -> None:
        self.minted: list[tuple[list[str], dict[str, str]]] = []
        self.fresh: list[bool] = []

    async def repositories_token(
        self, full_names: list[str], permissions: dict[str, str], *, fresh: bool = False
    ) -> InstallationToken:
        self.minted.append((list(full_names), dict(permissions)))
        self.fresh.append(fresh)
        return InstallationToken(TOKEN, T0 + timedelta(hours=1), Installation(7, "Kahncode"))

    async def bot_identity(self) -> BotIdentity:
        return BotIdentity(slug="fact", name="fact[bot]", email="7+fact[bot]@users.noreply.github.com")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)
    return app


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "test")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"}


async def _run(client: AsyncClient) -> str:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


def _url(run_id: str) -> str:
    return f"/api/v1/runner/runs/{run_id}/github-token"


async def test_a_runner_of_the_runs_pool_gets_a_read_or_a_push_token(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    run_id, own = await _run(client), await _runner(app, "fact/docker")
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
    run_id, own, other = await _run(client), await _runner(app, "fact/docker"), await _runner(app, "_factory/local")
    body = {"access": "write", "repositories": [REPO]}
    assert (await client.post(_url(run_id), json=body, headers=other)).status_code == HTTPStatus.FORBIDDEN
    elsewhere = {"access": "read", "repositories": [REPO, "Kahncode/elsewhere"]}
    assert (await client.post(_url(run_id), json=elsewhere, headers=own)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.post(_url("nope"), json=body, headers=own)).status_code == HTTPStatus.NOT_FOUND
    ended = {"status": "finished", "outcome": "succeeded", "ended_at": T0.isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK
    assert (await client.post(_url(run_id), json=body, headers=own)).status_code == HTTPStatus.CONFLICT
    assert fake.minted == []


async def test_without_the_app_the_api_says_so(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured(_settings: object = None) -> None:
        msg = "GitHub App not configured"
        raise GitHubAppConfigError(msg)

    monkeypatch.setattr(github_app, "shared_app", unconfigured)
    run_id, own = await _run(client), await _runner(app, "fact/docker")
    answer = await client.post(_url(run_id), json={"access": "read", "repositories": [REPO]}, headers=own)
    assert answer.status_code == HTTPStatus.SERVICE_UNAVAILABLE


async def test_an_internal_task_with_a_subject_gets_the_subjects_repositories(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    """The factory project has no repositories: its onboarding run's workspace is its subject's."""
    key = "fact:_factory/onboard-fact"
    async with app.state.sessions() as session:
        await create_internal_task(
            session, FACTORY_PROJECT, "onboard-fact", title="t", body="", work_type="chore", subject="fact"
        )
    body = {"workflow_id": "wf-2", "project": FACTORY_PROJECT, "task_key": key, "workflow_type": "onboard"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]

    read = {"access": "read", "repositories": [REPO]}
    granted = await client.post(
        _url(run_id), json=read, headers=await _runner(app, "_factory/local")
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
