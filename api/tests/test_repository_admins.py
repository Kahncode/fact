"""
A project lists only repositories its admins administer: at `configure`, at activation and in each config version.

GitHub says each login's permission on each repository; the project's admins are its `project_access` rows.
"""

from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any

import httpx
import pytest
from fact.api.auth.access import Principal, Viewer
from fact.api.onboarding import chosen_repositories
from fact.api.repository_admins import require_chosen_admin
from fact.api.run_start import FoundTask, admitted_workspace
from fact.core.access_models import User
from fact.core.enums import ProjectStatus
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.models import Project, Repository, Run
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fact.core.settings import ProjectRef, Settings
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from run_start_env import Connection
from sqlalchemy import select

NAME, HOME, LIB = "acme", "acme/home", "acme/lib"
HOME_ONLY = f"""name: acme
fact: "~0.14"
workflows:
  default: standard
runner_pool: local
repositories:
  - full_name: {HOME}
    role: app
"""
PROJECT_YAML = f"""{HOME_ONLY}  - full_name: {LIB}
    role: lib
"""


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass
class FakeGitHub:
    """The App on acme/home and acme/lib: each repository's permission per login, the home's `.fact/project.yaml`."""

    permissions: dict[str, dict[str, str]] = field(default_factory=lambda: {HOME: {}, LIB: {}})
    project_yaml: str | None = None
    down: bool = False  # permission reads fail
    asked: list[str] = field(default_factory=list)  # each `<repo>:<login>` read

    async def installation_token(self, full_name: str) -> _Token:
        if full_name not in self.permissions:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return _Token("tok")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/repos/{HOME}":
            return httpx.Response(200, json={"full_name": HOME, "default_branch": "main"})
        if path == f"/repos/{HOME}/contents/.fact/project.yaml" and self.project_yaml is not None:
            return httpx.Response(200, text=self.project_yaml)
        for repo, logins in self.permissions.items():
            prefix = f"/repos/{repo}/collaborators/"
            if path.startswith(prefix):
                login = path.removeprefix(prefix).split("/")[0]
                self.asked.append(f"{repo}:{login}")
                if self.down:
                    return httpx.Response(502, json={"message": "Bad Gateway"})
                if login in logins:
                    return httpx.Response(200, json={"permission": logins[login]})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


class FakeTemporal:
    """Start workflows and take gate answers, recording each answer's data."""

    def __init__(self) -> None:
        self.answers: list[dict[str, Any]] = []

    async def start_workflow(self, *_args: object, **_kwargs: object) -> None:
        return None

    def get_workflow_handle(self, _workflow_id: str) -> FakeTemporal:
        return self

    async def execute_update(self, _name: str, answer: Any, **_kwargs: object) -> None:  # noqa: ANN401
        self.answers.append(answer.data)


async def _onboarding(client: AsyncClient) -> dict:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()


async def _status(app: FastAPI) -> tuple[str, list[str]]:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == NAME))
        assert project is not None
        repos = await session.scalars(select(Repository.full_name).where(Repository.project_id == project.id))
        return project.status, sorted(repos)


async def test_activation_refuses_a_repository_none_of_the_projects_admins_administers(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    await _onboarding(client)
    await person(app, "ada", {NAME: "admin"}, login="ada")
    await person(app, "bob", {NAME: "member"}, login="bob")  # a member's admin on it does not count
    github.permissions[LIB] = {"ada": "write", "bob": "admin"}
    github.project_yaml = PROJECT_YAML

    refused = await client.post(f"/api/v1/projects/{NAME}/activate")

    assert refused.status_code == HTTPStatus.CONFLICT, refused.text
    assert LIB in refused.json()["detail"]
    assert "a project lists only repositories its admins administer" in refused.json()["detail"]
    assert await _status(app) == ("onboarding", [HOME])

    github.down = True  # GitHub not answering decides nothing: asked again
    assert (await client.post(f"/api/v1/projects/{NAME}/activate")).status_code == HTTPStatus.SERVICE_UNAVAILABLE

    github.down, github.permissions[LIB] = False, {"ada": "admin"}
    activated = await client.post(f"/api/v1/projects/{NAME}/activate")

    assert activated.status_code == HTTPStatus.OK, activated.text
    assert await _status(app) == ("active", [HOME, LIB])


async def test_a_version_is_recorded_only_once_an_admin_administers_what_it_adds(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    await _onboarding(client)
    await person(app, "ada", {NAME: "admin"}, login="ada")
    github.project_yaml = HOME_ONLY
    assert (await client.post(f"/api/v1/projects/{NAME}/activate")).status_code == HTTPStatus.OK
    assert github.asked == []  # the home alone: nothing to check
    version = {"repositories": [{"full_name": HOME, "role": "app"}, {"full_name": LIB, "role": "lib"}]}

    refused = await client.put(f"/api/v1/projects/{NAME}/repositories", json=version)
    github.down = True
    unresolved = await client.put(f"/api/v1/projects/{NAME}/repositories", json=version)
    github.down, github.permissions[LIB] = False, {"ada": "admin"}
    recorded = await client.put(f"/api/v1/projects/{NAME}/repositories", json=version)
    github.asked.clear()
    again = await client.put(f"/api/v1/projects/{NAME}/repositories", json=version)

    assert (refused.status_code, unresolved.status_code) == (HTTPStatus.CONFLICT, HTTPStatus.SERVICE_UNAVAILABLE)
    assert LIB in refused.json()["detail"]
    assert (recorded.status_code, again.status_code) == (HTTPStatus.OK, HTTPStatus.OK)
    assert await _status(app) == ("active", [HOME, LIB])
    assert github.asked == []  # recorded: a later version adding nothing asks nothing


async def _viewer(app: FastAPI, login: str) -> Viewer:
    await person(app, login, login=login)
    async with app.state.sessions() as session:
        user_id = await session.scalar(select(User.id).where(User.github_login == login))
    return Viewer(Principal.USER, user_id=user_id)


async def test_a_configure_answer_choosing_a_repository_the_person_does_not_admin_is_refused(
    app: FastAPI, settings: Settings, github: FakeGitHub
) -> None:
    github.permissions[LIB] = {"ada": "write"}
    ada = await _viewer(app, "ada")

    async with app.state.sessions() as session:
        with pytest.raises(HTTPException) as refused:
            await require_chosen_admin(session, settings, ada, [LIB])
        with pytest.raises(HTTPException) as unreachable:
            await require_chosen_admin(session, settings, ada, ["acme/elsewhere"])  # the App does not reach it
        github.permissions[LIB] = {"ada": "admin"}
        await require_chosen_admin(session, settings, ada, [LIB])

    assert refused.value.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert f"ada is not admin on {LIB}" in refused.value.detail
    assert unreachable.value.status_code == HTTPStatus.UNPROCESSABLE_CONTENT


async def test_a_factory_admins_configure_answer_skips_the_check(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    temporal = FakeTemporal()
    app.state.temporal = Connection(temporal)  # type: ignore[arg-type]
    run_id = (await _onboarding(client))["run_id"]
    data = {"repositories": [{"full_name": HOME}, {"full_name": LIB, "role": "lib"}]}
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        assert await chosen_repositories(session, run, data) == [LIB]  # the home is not a choice
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    root = await person(app, "root", factory_admin=True)
    async with AsyncClient(
        transport=transport, base_url="http://test", headers=cookie_headers(root, "http://test")
    ) as c:
        answered = await c.post(f"/api/v1/runs/{run_id}/gates/configure", json={"decision": "approve", "data": data})

    assert answered.status_code == HTTPStatus.OK, answered.text
    assert temporal.answers == [data]
    assert github.asked == []  # never asked


async def test_a_runs_workspace_holds_only_the_repositories_the_api_admitted(app: FastAPI) -> None:
    """A version the worker refused still lists `other/repo` on the default branch: no run of it clones it."""
    async with app.state.sessions() as session:
        project = Project(name=NAME, home_repo=HOME, status=ProjectStatus.ACTIVE)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name=LIB))
        await session.commit()
        listed = [RepositoryConfig(full_name=n, role="code") for n in (HOME, LIB, "other/repo")]
        config = ProjectConfig.model_construct(repositories=listed)
        found = FoundTask(ProjectRef(name=NAME, home=HOME), config, check=None)  # type: ignore[arg-type]

        workspace = await admitted_workspace(session, found)

    assert [r.full_name for r in workspace.config.repositories] == [HOME, LIB]
