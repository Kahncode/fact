"""Onboarding's `detect` (`fact.worker.home_detect.read_home`) against a fake GitHub API."""

import base64
from dataclasses import dataclass, field

import httpx
import pytest
from change_set_github import private_key
from fact.core.github import GitHubApp
from fact.core.onboarding import DetectHomeInput, HomeState
from fact.core.version import VERSION
from fact.worker.home_detect import Registered, read_home

HOME = "acme/widget"
BRANCH = "fact/fact-factory-onboard-widget"
SPEC = DetectHomeInput(
    run_id="run-1", stage_id="detect", attempt=1, project="widget", home=HOME, default_branch="main", branch=BRANCH
)
WRITE = {"contents": "write", "pull_requests": "write"}


@dataclass
class Repo:
    """What the fake GitHub holds of the home."""

    permissions: dict = field(default_factory=lambda: dict(WRITE))
    archived: bool = False
    empty: bool = False
    pulls: list[dict] = field(default_factory=list)
    project_yaml: str | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per route
        path = request.url.path
        if path == f"/repos/{HOME}/installation":
            return httpx.Response(200, json={"id": 1, "account": {"login": "acme"}, "permissions": self.permissions})
        if path == "/app/installations/1/access_tokens":
            return httpx.Response(201, json={"token": "ghs_x", "expires_at": "2099-01-01T00:00:00Z"})
        if path == f"/repos/{HOME}":
            return httpx.Response(200, json={"default_branch": "main", "archived": self.archived})
        if path == f"/repos/{HOME}/git/ref/heads/main":
            return httpx.Response(409 if self.empty else 200, json={"message": "Git Repository is empty."})
        if path == f"/repos/{HOME}/pulls":
            assert request.url.params["head"] == f"acme:{BRANCH}"
            return httpx.Response(200, json=self.pulls)
        if path == f"/repos/{HOME}/contents/.fact/project.yaml" and self.project_yaml is not None:
            return httpx.Response(200, json={"content": base64.b64encode(self.project_yaml.encode()).decode()})
        return httpx.Response(404, json={"message": "Not Found"})


async def _read(repo: Repo, projects: list[Registered] | None = None) -> object:
    app = GitHubApp(1, private_key(), api_url="https://gh.test", transport=httpx.MockTransport(repo.handle))
    return await read_home(app, SPEC, projects or [])


def _yaml(fact: str) -> str:
    return f'name: widget\nfact: "{fact}"\nrepositories:\n  - {{full_name: {HOME}, role: app}}\nworkflows:\n  default: standard\n'


PR = {"number": 3, "html_url": f"https://github.com/{HOME}/pull/3", "head": {"sha": "abc"}}
MINOR = ".".join(VERSION.split(".")[:2])


@pytest.mark.parametrize(
    ("repo", "state"),
    [
        (Repo(permissions={"contents": "read", "pull_requests": "write"}), HomeState.NO_PUSH),
        (Repo(archived=True), HomeState.ARCHIVED),
        (Repo(empty=True), HomeState.EMPTY),
        (Repo(pulls=[PR]), HomeState.PR_OPEN),
        (Repo(), HomeState.NO_FACT),
        (Repo(project_yaml=_yaml(f"~{MINOR}")), HomeState.FACT),
    ],
)
async def test_each_home_state(repo: Repo, state: HomeState) -> None:
    home = await _read(repo)

    assert home.state == state
    assert home.range_ok


async def test_a_project_registered_with_the_home_ends_the_run_naming_it() -> None:
    projects = [Registered("widget", HOME, "onboarding"), Registered("gadget", "ACME/widget", "active")]

    home = await _read(Repo(), projects)

    assert (home.state, home.registered) == (HomeState.REGISTERED, "gadget")
    assert home.ends


async def test_a_range_excluding_this_version_is_said() -> None:
    home = await _read(Repo(project_yaml=_yaml("~0.1")))

    assert (home.state, home.range_ok) == (HomeState.FACT, False)
    assert "~0.1" in home.reason
