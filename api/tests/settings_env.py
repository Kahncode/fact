"""The Settings tests' GitHub: the App installed on `remote`'s home, with its `.fact/` files, recording what it is sent."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
import pytest
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.github.app_models import AppInfo, Installation, InstallationToken

HOME = "Kahncode/remote"  # the `remote` project of the API tests' fact.yaml: no checkout, so read from GitHub
EXPIRES = datetime(2026, 11, 29, 13, tzinfo=UTC)
PROJECT_YAML = f"""name: remote
fact: "~0.22"
repositories:
  - full_name: {HOME}
    role: backend
task_source:
  type: github
  repo: {HOME}
workflows:
  plan: plan
"""
STANDARD_YAML = """stages:
  checks:
    prompt: fix_checks
    max_fixes: 3
"""
STANDARD_PY = """from fact.sdk import Agent, ChangeSet, ClassifyRules, Workflow, workflow

METHOD = "rebase"


@workflow("standard")
class Standard(Workflow):
    implement = Agent("Implement")
    ship = ChangeSet(merge_method=METHOD, auto_merge=False, classify=ClassifyRules(api_paths=["api/openapi.json"]))


@workflow("hotfix")
class Hotfix(Standard):  # no `hotfix.yaml`: valid, and still listed with its change set
    pass
"""


@dataclass
class FakeGitHub:
    """GitHub as the App sees it: the repositories it is installed on, the home's files, the labels it was sent."""

    installed: set[str] = field(default_factory=lambda: {HOME})
    files: dict[str, str] = field(
        default_factory=lambda: {
            ".fact/project.yaml": PROJECT_YAML,
            ".fact/workflows/standard.yaml": STANDARD_YAML,
            ".fact/workflows/_draft.yaml": "not: [valid",
            ".fact/workflows/standard.py": STANDARD_PY,
        }
    )
    created: list[str] = field(default_factory=list)
    public: set[str] = field(default_factory=set)  # the installed repositories that are public on GitHub
    permissions: dict[str, str] = field(default_factory=dict)  # what the installation grants its tokens
    paths: list[str] = field(default_factory=list)  # each request's path, in order

    async def app_info(self) -> AppInfo:
        return AppInfo(id=12, slug="fact-factory", name="fact")

    async def installation_token(self, full_name: str) -> InstallationToken:
        if full_name not in self.installed:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return InstallationToken("ghs_secret", EXPIRES, Installation(34, "Kahncode"), self.permissions)

    async def is_public(self, full_name: str) -> bool:
        await self.installation_token(full_name)
        return full_name in self.public

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        path = request.url.path.removeprefix(f"/repos/{HOME}/")
        if path == "contents/.fact/workflows":
            names = [f.rsplit("/", 1)[1] for f in self.files if f.startswith(".fact/workflows/")]
            return httpx.Response(200, json=[{"name": n, "type": "file"} for n in names])
        if path.startswith("contents/") and path.removeprefix("contents/") in self.files:
            return httpx.Response(200, text=self.files[path.removeprefix("contents/")])
        if path == "labels" and request.method == "GET":
            return httpx.Response(200, json=[])
        if path == "labels":
            self.created.append(request.content.decode())
            return httpx.Response(201, json={})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake
