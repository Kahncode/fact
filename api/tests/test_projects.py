"""The project registry: projects created through the API, checked against a fake GitHub."""

from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.onboarding import register
from fact.api.projects import sync_registry
from fact.core.enums import RunStatus
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.models import Project, Run
from fact.core.onboarding import OnboardingChoices
from fact.core.organization_models import Organization
from fact.core.project_names import (
    DEFAULT_ORGANIZATION,
    SYSTEM_NAME_RULE,
)
from fact.core.settings import CONFIG_VAR, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import AppInfo
from mirror_github import MirrorGitHub
from run_start_env import Connection, FailingClient
from sqlalchemy import select
from task_repo import PROJECT, PROJECT_YAML, TASK_REPO

HOME = "acme/home"


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass
class FakeHomes:
    """GitHub as the App sees it: the homes it is installed on, each with its `.fact/project.yaml` (None: none)."""

    files: dict[str, str | None] = field(default_factory=dict)
    issues: MirrorGitHub | None = None  # serves acme's task repository

    def app_jwt(self) -> str:
        return "jwt"

    async def installation_token(self, full_name: str) -> _Token:
        if full_name not in self.files and full_name != TASK_REPO:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return _Token(f"tok-{full_name}")

    async def links_token(self, full_name: str, others: Collection[str]) -> _Token:
        del others
        return await self.installation_token(full_name)

    async def app_info(self) -> AppInfo:
        return AppInfo()

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path in {f"/repos/{h}/installation" for h in self.files}:
            return httpx.Response(200, json={"permissions": {"contents": "write", "pull_requests": "write"}})
        if request.url.path.endswith("/installation"):
            return httpx.Response(404, json={"message": "Not Found"})
        if request.url.path in {f"/repos/{h}" for h in self.files}:
            return httpx.Response(200, json={"default_branch": "main"})
        if self.issues is not None and "/contents/" not in request.url.path:
            return self.issues.handle(request)
        home = next((h for h in self.files if request.url.path == f"/repos/{h}/contents/.fact/project.yaml"), None)
        text = self.files.get(home) if home else None
        if text is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, text=text)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch, acme_github: MirrorGitHub) -> FakeHomes:
    fake = FakeHomes({HOME: PROJECT_YAML}, acme_github)
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


async def _onboard(client: AsyncClient, name: str = PROJECT) -> dict:
    """Create the project, live at once: its home holds a valid `.fact/`."""
    created = await client.post("/api/v1/projects", json={"name": name, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    assert created.json()["status"] == "active"
    return created.json()


@pytest.mark.usefixtures("github")
async def test_an_onboarded_project_runs_tasks_without_fact_yaml(app: FastAPI, client: AsyncClient) -> None:
    activated = await _onboard(client)

    assert [r["full_name"] for r in activated["repositories"]] == [HOME]
    detail = (await client.get(f"/api/v1/projects/{PROJECT}")).json()
    assert detail["pools"] == [f"{PROJECT}/local"]
    assert detail["settings"]["task_source"] == {"type": "github", "repo": TASK_REPO}
    temporal = FailingClient()
    app.state.temporal = Connection(temporal)
    started = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})
    assert started.status_code == HTTPStatus.CREATED, started.text
    assert started.json()["project"] == PROJECT
    assert [i.task.key for i in temporal.inputs] == ["gh:acme/app#6"]


async def test_a_project_reads_its_settings_from_github(client: AsyncClient, github: FakeHomes) -> None:
    await _onboard(client)
    gpu = "pools: [{name: local}, {name: gpu, max_concurrent_runs: 5, priority: 1}]"
    github.files[HOME] = PROJECT_YAML.replace("pools: [{name: local}]", gpu)

    detail = (await client.get(f"/api/v1/projects/{PROJECT}")).json()

    assert detail["pools"] == [f"{PROJECT}/gpu", f"{PROJECT}/local"]  # as on GitHub now, by priority


@pytest.mark.usefixtures("github")
async def test_creating_a_project_whose_home_the_app_cannot_reach_registers_nothing(client: AsyncClient) -> None:
    answer = await client.post("/api/v1/projects", json={"name": PROJECT, "home": "acme/elsewhere"})

    assert answer.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert "the GitHub App cannot reach acme/elsewhere" in answer.json()["detail"]
    assert [p["name"] for p in (await client.get("/api/v1/projects")).json()] == []


@pytest.mark.usefixtures("github")
@pytest.mark.parametrize("name", ["_fact", "_tools"])
async def test_a_name_starting_with_an_underscore_is_refused(client: AsyncClient, name: str) -> None:
    answer = await client.post("/api/v1/projects", json={"name": name, "home": HOME})

    assert answer.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert SYSTEM_NAME_RULE in answer.text


@pytest.mark.usefixtures("github")
async def test_a_project_name_is_registered_once(client: AsyncClient) -> None:
    assert (
        await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME})
    ).status_code == HTTPStatus.CREATED
    again = await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME})
    assert again.status_code == HTTPStatus.CONFLICT
    assert (await client.get("/api/v1/projects/nope")).status_code == HTTPStatus.NOT_FOUND


@pytest.mark.usefixtures("github")
async def test_a_deleted_project_can_be_created_again_with_no_history(app: FastAPI, client: AsyncClient) -> None:
    created = await _onboard(client)
    async with app.state.sessions() as session:
        ended = {"task_key": "gh:acme/app#6", "workflow_type": "std", "status": RunStatus.FINISHED}
        session.add(Run(workflow_id="wf-1", project_id=created["id"], **ended))
        await session.commit()

    deleted = await client.request("DELETE", f"/api/v1/projects/{PROJECT}", json={"name": PROJECT})
    again = await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME})

    assert deleted.status_code == HTTPStatus.NO_CONTENT
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert [r["full_name"] for r in again.json()["repositories"]] == [HOME]
    async with app.state.sessions() as session:
        assert (await session.scalars(select(Run).where(Run.project_id == again.json()["id"]))).all() == []


@pytest.mark.usefixtures("github")
async def test_a_project_registered_in_a_dev_environment_is_internal(app: FastAPI, client: AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME})

    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
    assert project is not None
    assert project.internal


async def test_a_start_outside_a_dev_environment_leaves_no_project_internal_and_the_default_organization_once(
    app: FastAPI, settings: Settings
) -> None:
    production = settings.model_copy(update={"env": AppEnv.PRODUCTION})
    async with app.state.sessions() as session:
        await register(session, settings, PROJECT, HOME, "main", choices=OnboardingChoices())
        await session.commit()

    await sync_registry(production, app.state.sessions)

    async with app.state.sessions() as session:
        rows = await session.scalars(select(Project))
        assert [(p.name, p.organization and p.organization.name, p.internal) for p in rows] == [
            (PROJECT, DEFAULT_ORGANIZATION, False)
        ]
        assert (await session.scalars(select(Organization.name))).all() == [DEFAULT_ORGANIZATION]
