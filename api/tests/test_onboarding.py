"""New project: the repositories the App reaches, to pick a home from."""

from dataclasses import dataclass, field
from http import HTTPStatus

import httpx
import pytest
from fact.core.github import GitHubAppConfigError, GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.github.app_models import AppInfo
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from task_repo import PROJECT_YAML

HOME = "acme/home"  # PROJECT_YAML names it `acme`, with one repository, acme/home


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass
class FakeApp:
    """The App as onboarding sees it: the repositories it reaches, each with its `.fact/project.yaml` (None: none)."""

    files: dict[str, str | None] = field(default_factory=lambda: {HOME: PROJECT_YAML, "Kahncode/remote": None})

    async def app_info(self) -> AppInfo:
        return AppInfo(id=12, slug="fact-factory", name="fact")

    async def reachable_repositories(self) -> list[str]:
        return sorted(self.files, key=str.lower)

    async def installation_token(self, full_name: str) -> _Token:
        if full_name not in self.files:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return _Token(f"tok-{full_name}")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        home = next((h for h in self.files if request.url.path == f"/repos/{h}/contents/.fact/project.yaml"), None)
        text = self.files.get(home) if home else None
        if text is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, text=text)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    fake = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


@pytest.mark.usefixtures("github")
async def test_reachable_repositories_say_which_are_homes_already(client: AsyncClient) -> None:
    answer = (await client.get("/api/v1/github/repositories")).json()

    assert answer["install_url"] == "https://github.com/apps/fact-factory/installations/new"
    assert answer["repositories"] == [
        {"full_name": HOME, "project": None},
        {"full_name": "Kahncode/remote", "project": "remote"},  # registered by the tests' fact.yaml
    ]


async def test_reachable_repositories_say_when_the_app_is_not_configured(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unconfigured(_settings: object = None) -> None:
        msg = "set FACT_GITHUB_APP_ID"
        raise GitHubAppConfigError(msg)

    monkeypatch.setattr(github_app, "shared_app", unconfigured)

    answer = await client.get("/api/v1/github/repositories")

    assert answer.status_code == HTTPStatus.OK
    assert answer.json()["error"] == "the GitHub App is not configured: set FACT_GITHUB_APP_ID"


@pytest.mark.usefixtures("github")
async def test_a_repository_says_whether_its_default_branch_has_a_project_yaml(client: AsyncClient) -> None:
    found = await client.get(f"/api/v1/github/repositories/{HOME}/config")
    missing = await client.get("/api/v1/github/repositories/Kahncode/remote/config")
    unreachable = await client.get("/api/v1/github/repositories/acme/elsewhere/config")

    assert found.json() == {"full_name": HOME, "has_config": True}  # New project asks none of the template's options
    assert missing.json() == {"full_name": "Kahncode/remote", "has_config": False}
    assert unreachable.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.usefixtures("github")
async def test_a_person_who_does_not_admin_the_repository_is_not_told(app: FastAPI) -> None:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    headers = cookie_headers(await person(app, "ada", login="ada"), "http://test")
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as ada:
        refused = await ada.get(f"/api/v1/github/repositories/{HOME}/config")

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY  # the App's list leaves it out for her too
