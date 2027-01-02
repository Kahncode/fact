"""
A repository is confirmed once: every repository a project names is recorded, only an admin of it confirms it.

Activation and each config version record every repository, the home confirmed and any other waiting until a project
admin who is `admin` on it on GitHub confirms it.

GitHub says each login's permission on each repository; the project's admins are its `project_access` rows.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http import HTTPStatus

import httpx
import pytest
from fact.api.branch_checks import registering
from fact.api.onboarding_activation import activate_waiting
from fact.api.repository_confirmations import project_repositories, waiting
from fact.api.run_start import FoundTask, admitted_workspace
from fact.core.audit_models import AuditEntry
from fact.core.enums import ProjectStatus
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.models import Project, Repository
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fact.core.settings_sections import ProjectRef
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from runner_github_env import EMPTY_VERSION, runner_headers
from sqlalchemy import select

NAME, HOME, LIB = "acme", "acme/home", "acme/lib"
HOME_ONLY = f"""name: acme
fact: ">=0.36"
pools: [{{name: local}}]
repositories:
  - full_name: {HOME}
    role: app
"""
PROJECT_YAML = f"""{HOME_ONLY}  - full_name: {LIB}
    role: lib
"""
REPOSITORIES = f"/api/v1/runner/projects/{NAME}/repositories"
CONFIRM = f"/api/v1/projects/{NAME}/repositories/{LIB}/confirm"
WAITING = f"/api/v1/projects/{NAME}/repository-confirmations"


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass
class FakeGitHub:
    """The App on acme/home and acme/lib: each repository's permission per login, the home's `.fact/project.yaml`."""

    permissions: dict[str, dict[str, str]] = field(default_factory=lambda: {HOME: {}, LIB: {}})
    project_yaml: str | None = None
    asked: list[str] = field(default_factory=list)  # each `<repo>:<login>` read

    def app_jwt(self) -> str:
        return "jwt"

    async def installation_token(self, full_name: str) -> _Token:
        if full_name not in self.permissions:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return _Token("tok")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/repos/{HOME}/installation":
            return httpx.Response(200, json={"permissions": {"contents": "write", "pull_requests": "write"}})
        if path == f"/repos/{HOME}":
            return httpx.Response(200, json={"full_name": HOME, "default_branch": "main"})
        if path == f"/repos/{HOME}/contents/.fact/project.yaml" and self.project_yaml is not None:
            return httpx.Response(200, text=self.project_yaml)
        for repo, logins in self.permissions.items():
            prefix = f"/repos/{repo}/collaborators/"
            if path.startswith(prefix):
                login = path.removeprefix(prefix).split("/")[0]
                self.asked.append(f"{repo}:{login}")
                if login in logins:
                    return httpx.Response(200, json={"permission": logins[login]})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


def _as(app: FastAPI, cookie: str) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


async def _confirmed(app: FastAPI) -> dict[str, bool]:
    """Each repository the project recorded, and whether it is confirmed."""
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == NAME))
        assert project is not None
        rows = await session.scalars(select(Repository).where(Repository.project_id == project.id))
        return {r.full_name: r.confirmed_at is not None for r in rows}


async def _app_may_act_on(app: FastAPI) -> tuple[list[str], list[str]]:
    """Return the repositories the API acts on for acme, and the projects a check on `LIB` is read for."""
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == NAME))
        assert project is not None
        return await project_repositories(session, project), await registering(session, LIB)


async def _active(app: FastAPI, github: FakeGitHub, project_yaml: str) -> None:
    """Register acme as its admin ada would, then activate it with `project_yaml` on its home."""
    github.permissions[HOME] = {"ada": "admin", "bob": "admin", "cy": "admin"}  # the project's admins, by its home
    async with _as(app, await person(app, "ada", login="ada")) as ada:
        created = await ada.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    async with (
        app.state.sessions() as session,
        session.begin(),
    ):  # out of the dev organization, where roles do not count
        row = await session.scalar(select(Project).where(Project.name == NAME))
        assert row is not None
        row.internal = False
    github.project_yaml = project_yaml
    assert await activate_waiting(app.state, [NAME]) == [NAME]


async def test_activation_confirms_the_home_and_leaves_another_repository_waiting(
    app: FastAPI, github: FakeGitHub
) -> None:
    await _active(app, github, PROJECT_YAML)

    assert await _confirmed(app) == {HOME: True, LIB: False}
    assert await _app_may_act_on(app) == ([HOME], [])
    assert f"{LIB}:ada" not in github.asked  # nothing checks it on its own: an admin of it confirms it


async def test_a_config_change_adding_a_repository_leaves_it_waiting_and_one_adding_none_changes_nothing(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    await _active(app, github, HOME_ONLY)
    version = {**EMPTY_VERSION, "repositories": [{"full_name": HOME, "role": "app"}, {"full_name": LIB, "role": "lib"}]}
    github.asked.clear()
    runner = await runner_headers(app, f"{NAME}/local")

    added = await client.put(REPOSITORIES, json=version, headers=runner)
    assert added.status_code == HTTPStatus.OK, added.text
    assert await _confirmed(app) == {HOME: True, LIB: False}

    github.permissions[LIB] = {"ada": "admin"}
    async with _as(app, await person(app, "ada-again", {NAME: "admin"}, login="ada")) as ada:
        assert (await ada.post(CONFIRM)).status_code == HTTPStatus.OK
    renamed = {**EMPTY_VERSION, "repositories": [{"full_name": HOME, "role": "web"}, {"full_name": LIB, "role": "lib"}]}
    again = await client.put(REPOSITORIES, json=renamed, headers=runner)

    assert again.status_code == HTTPStatus.OK, again.text
    assert await _confirmed(app) == {HOME: True, LIB: True}
    assert await _app_may_act_on(app) == ([HOME, LIB], [NAME])
    assert github.asked == [f"{LIB}:ada"]  # the confirmation alone read GitHub: no version did


async def test_only_a_project_admin_who_is_admin_on_the_repository_confirms_it(
    app: FastAPI, github: FakeGitHub
) -> None:
    await _active(app, github, PROJECT_YAML)
    github.permissions[LIB] = {"bob": "write", "cy": "admin"}
    bob = await person(app, "bob", {NAME: "admin"}, login="bob")
    cy = await person(app, "cy", {NAME: "admin"}, login="cy")

    async with _as(app, bob) as as_bob:
        listed = (await as_bob.get(WAITING)).json()
        refused = await as_bob.post(CONFIRM)
    assert listed == {
        "waiting": [
            {
                "full_name": LIB,
                "role": "lib",
                "can_confirm": False,
                "reason": f"Confirming it needs admin on {LIB} on GitHub, which bob does not have",
            }
        ]
    }
    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert await _confirmed(app) == {HOME: True, LIB: False}

    async with _as(app, cy) as as_cy:
        assert (await as_cy.get(WAITING)).json()["waiting"][0]["can_confirm"] is True
        confirmed = await as_cy.post(CONFIRM)
        stored = await as_cy.post(CONFIRM)  # already confirmed: the answer's date is the one read back
        after = (await as_cy.get(WAITING)).json()

    assert confirmed.status_code == HTTPStatus.OK, confirmed.text
    assert confirmed.json()["confirmed_by"] == "cy"
    assert datetime.fromisoformat(stored.json()["confirmed_at"]).utcoffset() == timedelta(0)
    assert after == {"waiting": []}
    async with app.state.sessions() as session:
        audited = (await session.scalars(select(AuditEntry).where(AuditEntry.action == "repository.confirm"))).all()
    assert [(a.subject, a.via) for a in audited] == [(LIB, None)]


async def test_a_runs_workspace_holds_only_the_confirmed_repositories(app: FastAPI) -> None:
    """Its config names three: the home, a confirmed one, and one recorded but waiting, on a local factory too."""
    async with app.state.sessions() as session:
        project = Project(name=NAME, home_repo=HOME, status=ProjectStatus.ACTIVE, internal=True)
        session.add(project)
        await session.flush()
        session.add(Repository(project_id=project.id, full_name=LIB, confirmed_at=project.created_at))
        session.add(Repository(project_id=project.id, full_name="other/repo"))
        await session.commit()
        listed = [RepositoryConfig(full_name=n, role="code") for n in (HOME, LIB, "other/repo")]
        config = ProjectConfig.model_construct(repositories=listed)
        found = FoundTask(ProjectRef(name=NAME, home=HOME), config, check=None)

        workspace = await admitted_workspace(session, found)
        left = [r.full_name for r in await waiting(session, project)]

    assert [r.full_name for r in workspace.config.repositories] == [HOME, LIB]
    assert left == ["other/repo"]
