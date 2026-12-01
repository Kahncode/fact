"""New project onboarding: the repositories the App reaches, the home check, and registering a project paused."""

from dataclasses import dataclass, field
from http import HTTPStatus

import httpx
import pytest
from fact.core.github import GitHubAppConfigError, GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.github.app import AppInfo
from httpx import AsyncClient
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


@pytest.mark.parametrize(
    ("home", "file", "error"),
    [
        ("acme/elsewhere", None, ("access_error", "the GitHub App cannot reach acme/elsewhere")),
        (HOME, None, ("config_error", "acme/home has no .fact/project.yaml")),
        (HOME, "name: [", ("config_error", ".fact/project.yaml is invalid")),
    ],
    ids=["no_access", "missing", "invalid"],
)
async def test_checking_a_home_says_whether_access_or_config_is_missing(
    client: AsyncClient, github: FakeApp, home: str, file: str | None, error: tuple[str, str]
) -> None:
    github.files[HOME] = file
    field, message = error

    answer = (await client.post("/api/v1/project-checks", json={"home": home})).json()

    assert answer["ok"] is False
    assert message in answer[field]
    assert answer[{"access_error": "config_error", "config_error": "access_error"}[field]] is None
    assert len((await client.get("/api/v1/projects")).json()) == 3  # noqa: PLR2004 - fact, factory, remote: nothing new


@pytest.mark.usefixtures("github")
async def test_a_checked_home_registers_paused_under_its_configured_name(client: AsyncClient) -> None:
    check = (await client.post("/api/v1/project-checks", json={"home": HOME})).json()
    assert (check["ok"], check["name"], check["repositories"], check["project"]) == (True, "acme", [HOME], None)

    created = await client.post("/api/v1/projects", json={"name": check["name"], "home": HOME, "paused": True})

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert created.json()["paused"] is True
    again = (await client.post("/api/v1/project-checks", json={"home": HOME})).json()
    assert again["project"] == "acme"
