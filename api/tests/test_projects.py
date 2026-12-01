"""The project registry: projects created through the API, checked against a fake GitHub, and fact.yaml's imported once."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.app import create_app
from fact.api.projects import sync_projects
from fact.core.enums import RunStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.local_auth import auth_headers
from fact.core.models import Project, Run
from fact.core.settings import CONFIG_VAR, REPO_ROOT, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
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

    async def installation_token(self, full_name: str) -> _Token:
        if full_name not in self.files and full_name != TASK_REPO:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return _Token(f"tok-{full_name}")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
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


@pytest.mark.usefixtures("github")
async def test_a_project_created_through_the_api_runs_tasks_without_fact_yaml(
    app: FastAPI, client: AsyncClient, checkout: Path
) -> None:
    created = await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME, "path": checkout.as_posix()})

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert [r["full_name"] for r in created.json()["repositories"]] == [HOME]
    detail = (await client.get(f"/api/v1/projects/{PROJECT}")).json()
    assert detail["settings"]["runner_pool"] == "local"  # read from .fact/project.yaml
    assert detail["pool"] == {
        "pool": "local",
        "kind": "local",
        "max_concurrent_runs": 2,
        "active": 0,
        "slots": 0,
        "projects": [PROJECT, FACTORY_PROJECT],  # the factory project's pool: `factory.runner_pool`, local here
        "runners": [],
        "hold": "no runner of pool local is connected",
    }
    assert detail["settings"]["task_source"] == {"kind": "github", "repo": TASK_REPO}
    temporal = FailingClient()
    app.state.temporal = Connection(temporal)  # type: ignore[arg-type]
    started = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})
    assert started.status_code == HTTPStatus.CREATED, started.text
    assert started.json()["project"] == PROJECT
    assert [i.task.key for i in temporal.inputs] == ["gh:acme/app#6"]


async def test_a_project_without_a_checkout_reads_its_settings_from_github(
    client: AsyncClient, github: FakeHomes
) -> None:
    assert (
        await client.post("/api/v1/projects", json={"name": PROJECT, "home": HOME})
    ).status_code == HTTPStatus.CREATED
    github.files[HOME] = PROJECT_YAML.replace("runner_pool: local", "runner_pool: gpu")

    detail = (await client.get(f"/api/v1/projects/{PROJECT}")).json()

    assert detail["path"] is None
    assert detail["settings"]["runner_pool"] == "gpu"  # as on GitHub now
    assert detail["pool"] is None  # the factory settings define no such pool


@pytest.mark.parametrize(
    ("home", "file", "error"),
    [
        ("acme/elsewhere", PROJECT_YAML, "the GitHub App cannot reach acme/elsewhere"),
        (HOME, None, "acme/home has no .fact/project.yaml"),
        (HOME, "name: acme\n", ".fact/project.yaml is invalid"),
        (HOME, "name: [", ".fact/project.yaml is invalid"),
    ],
    ids=["no_access", "missing", "invalid", "unparsable"],
)
async def test_creating_a_project_fails_clearly_and_registers_nothing(
    client: AsyncClient, github: FakeHomes, home: str, file: str | None, error: str
) -> None:
    github.files[HOME] = file

    answer = await client.post("/api/v1/projects", json={"name": PROJECT, "home": home})

    assert answer.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert error in answer.json()["detail"]
    assert [p["name"] for p in (await client.get("/api/v1/projects")).json()] == [FACTORY_PROJECT]


@pytest.mark.usefixtures("github")
async def test_the_factory_project_name_is_refused(client: AsyncClient) -> None:
    answer = await client.post("/api/v1/projects", json={"name": FACTORY_PROJECT, "home": HOME})

    assert answer.status_code == HTTPStatus.CONFLICT
    assert "reserved" in answer.json()["detail"]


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
    settings = _settings(tmp_path, monkeypatch, listed)
    for _ in range(2):  # two starts on one database
        app = create_app(settings)
        with capture_logs() as logs:
            async with app.router.lifespan_context(app):
                async with app.state.sessions() as session:
                    rows = (await session.scalars(select(Project))).all()
                transport = ASGITransport(app=app)
                headers = auth_headers(settings)
                async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
                    names = [p["name"] for p in (await client.get("/api/v1/projects")).json()]
        assert [(r.name, r.home_repo, r.path) for r in rows] == [
            (PROJECT, HOME, checkout.as_posix()),
            (FACTORY_PROJECT, "Kahncode/fact", (REPO_ROOT / "factory").as_posix()),  # registered by the API itself
        ]
        assert names == [PROJECT, FACTORY_PROJECT]
        assert any(e["event"] == "fact_yaml_projects_deprecated" for e in logs)
    reset_settings()


@pytest.mark.usefixtures("github")
async def test_a_deleted_project_can_be_created_again_with_no_history(app: FastAPI, client: AsyncClient) -> None:
    body = {"name": PROJECT, "home": HOME}
    created = (await client.post("/api/v1/projects", json=body)).json()
    async with app.state.sessions() as session:
        ended = {"task_key": "gh:acme/app#6", "workflow_type": "std", "status": RunStatus.FINISHED}
        session.add(Run(workflow_id="wf-1", project_id=created["id"], **ended))
        await session.commit()

    deleted = await client.request("DELETE", f"/api/v1/projects/{PROJECT}", json={"name": PROJECT})
    again = await client.post("/api/v1/projects", json=body)

    assert deleted.status_code == HTTPStatus.NO_CONTENT
    assert again.status_code == HTTPStatus.CREATED, again.text
    assert [r["full_name"] for r in again.json()["repositories"]] == [HOME]
    async with app.state.sessions() as session:
        assert (await session.scalars(select(Run))).all() == []


async def test_fact_yaml_projects_are_not_imported_outside_a_dev_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app: FastAPI
) -> None:
    listed = f"projects:\n  - name: {PROJECT}\n    home: {HOME}\n"
    production = _settings(tmp_path, monkeypatch, listed).model_copy(update={"env": AppEnv.PRODUCTION})

    await sync_projects(production, app.state.sessions)

    async with app.state.sessions() as session:
        assert [p.name for p in await session.scalars(select(Project))] == [FACTORY_PROJECT]  # registered all the same
    reset_settings()
