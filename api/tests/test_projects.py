"""The project registry: projects created through the API, checked against a fake GitHub, and fact.yaml's imported once."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.app import create_app
from fact.api.onboarding import register
from fact.api.projects import sync_projects
from fact.core.enums import RunStatus
from fact.core.factory_project import (
    DEFAULT_ORGANIZATION,
    FACTORY_ORGANIZATION,
    FACTORY_PROJECT,
    SYSTEM_NAME_RULE,
)
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.local_auth import auth_headers
from fact.core.models import Project, Run
from fact.core.onboarding import OnboardingChoices
from fact.core.organization_models import Organization
from fact.core.settings import CONFIG_VAR, REPO_ROOT, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import AppInfo
from mirror_github import MirrorGitHub
from run_start_env import Connection, FailingClient
from sqlalchemy import select
from structlog.testing import capture_logs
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


def _settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projects: str = "") -> Settings:
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\n{projects}", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    return Settings()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield _settings(tmp_path, monkeypatch)  # fact.yaml lists no project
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
    [pool] = detail["pools"]
    assert pool == {
        "pool": f"{PROJECT}/local",  # its own pool: none declared, one `local`
        "pool_type": "runners",
        "max_concurrent_runs": 2,
        "active": 0,
        "slots": 0,
        "priority": 0,
        "granted_at": None,
        "project": PROJECT,  # never the factory project, whose pool is its own
        "runners": [],
        "hold": f"no runner of pool {PROJECT}/local is connected",
        "pause": None,
    }
    assert detail["settings"]["task_source"] == {"type": "github", "repo": TASK_REPO}
    temporal = FailingClient()
    app.state.temporal = Connection(temporal)  # type: ignore[arg-type]
    started = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})
    assert started.status_code == HTTPStatus.CREATED, started.text
    assert started.json()["project"] == PROJECT
    assert [i.task.key for i in temporal.inputs] == ["gh:acme/app#6"]


async def test_a_project_without_a_checkout_reads_its_settings_from_github(
    client: AsyncClient, github: FakeHomes
) -> None:
    await _onboard(client)
    gpu = "pools: [{name: local}, {name: gpu, max_concurrent_runs: 5, priority: 1}]"
    github.files[HOME] = PROJECT_YAML.replace("pools: [{name: local}]", gpu)

    detail = (await client.get(f"/api/v1/projects/{PROJECT}")).json()

    assert detail["path"] is None
    assert [(p["pool"], p["priority"], p["max_concurrent_runs"]) for p in detail["pools"]] == [  # as on GitHub now
        (f"{PROJECT}/gpu", 1, 5),
        (f"{PROJECT}/local", 0, 2),
    ]


@pytest.mark.usefixtures("github")
async def test_creating_a_project_whose_home_the_app_cannot_reach_registers_nothing(client: AsyncClient) -> None:
    answer = await client.post("/api/v1/projects", json={"name": PROJECT, "home": "acme/elsewhere"})

    assert answer.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert "the GitHub App cannot reach acme/elsewhere" in answer.json()["detail"]
    assert [p["name"] for p in (await client.get("/api/v1/projects")).json()] == [FACTORY_PROJECT]


@pytest.mark.usefixtures("github")
@pytest.mark.parametrize("name", [FACTORY_PROJECT, "_tools"])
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


async def test_fact_yaml_projects_are_imported_once_with_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, checkout: Path
) -> None:
    listed = f"projects:\n  - name: {PROJECT}\n    home: {HOME}\n    path: {checkout.as_posix()}\n"
    listed += f"  - name: _{PROJECT}\n    home: {HOME}\n"  # a system name: skipped
    settings = _settings(tmp_path, monkeypatch, listed)
    for _ in range(2):  # two starts on one database
        app = create_app(settings)
        with capture_logs() as logs:
            async with app.router.lifespan_context(app):
                async with app.state.sessions() as session:
                    rows = (await session.scalars(select(Project))).all()
                    orgs = (await session.scalars(select(Organization.name).order_by(Organization.id))).all()
                transport = ASGITransport(app=app)
                headers = auth_headers(settings)
                async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
                    names = [p["name"] for p in (await client.get("/api/v1/projects")).json()]
        assert [(r.name, r.home_repo, r.path, r.organization.name) for r in rows] == [
            (PROJECT, HOME, checkout.as_posix(), FACTORY_ORGANIZATION),  # a dev environment's: alongside the factory
            (FACTORY_PROJECT, "Kahncode/fact", (REPO_ROOT / "factory").as_posix(), FACTORY_ORGANIZATION),
        ]
        assert orgs == [FACTORY_ORGANIZATION, DEFAULT_ORGANIZATION]  # ensured once: the second start adds nothing
        assert names == [FACTORY_PROJECT, PROJECT]  # by name: `_` sorts first
        assert any(e["event"] == "fact_yaml_projects_deprecated" for e in logs)
    reset_settings()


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


async def test_fact_yaml_projects_are_not_imported_outside_a_dev_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app: FastAPI
) -> None:
    listed = f"projects:\n  - name: {PROJECT}\n    home: {HOME}\n"
    production = _settings(tmp_path, monkeypatch, listed).model_copy(update={"env": AppEnv.PRODUCTION})

    await sync_projects(production, app.state.sessions)

    async with app.state.sessions() as session:
        assert [p.name for p in await session.scalars(select(Project))] == [FACTORY_PROJECT]  # registered all the same
    reset_settings()


@pytest.mark.usefixtures("github")
async def test_a_project_registered_in_a_dev_environment_is_the_factory_s(app: FastAPI, client: AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME})

    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
    assert project is not None
    assert project.organization is not None
    assert project.organization.name == FACTORY_ORGANIZATION


async def test_outside_a_dev_environment_a_project_is_default_s_and_the_factory_project_the_factory_s(
    app: FastAPI, settings: Settings
) -> None:
    production = settings.model_copy(update={"env": AppEnv.PRODUCTION})
    async with app.state.sessions() as session:
        await register(session, production, PROJECT, HOME, "main", choices=OnboardingChoices())
        session.add(Project(name="older", home_repo="acme/older"))  # registered before organizations
        await session.commit()

    await sync_projects(production, app.state.sessions)

    async with app.state.sessions() as session:
        rows = await session.scalars(select(Project).order_by(Project.name))
        assert {p.name: p.organization.name for p in rows if p.organization} == {
            FACTORY_PROJECT: FACTORY_ORGANIZATION,
            PROJECT: DEFAULT_ORGANIZATION,
            "older": DEFAULT_ORGANIZATION,
        }
