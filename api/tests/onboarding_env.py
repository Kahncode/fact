"""The onboarding tests' world: the App on the new project's home and a Temporal that records its workflows."""

from dataclasses import dataclass, field

import httpx
import pytest
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.types import RunInput
from fastapi import FastAPI
from routing_env import FakeRoute
from run_start_env import Connection

NAME, HOME = "acme", "acme/home"  # PROJECT_YAML names acme/home, role `backend`
KEY = f"fact:{FACTORY_PROJECT}/edit-1"  # its setup is the first edit of the factory's
NEEDED = {"contents": "write", "pull_requests": "write"}


@dataclass(frozen=True)
class _Token:
    token: str


@dataclass(frozen=True)
class _Info:
    slug: str


@dataclass
class FakeHome:
    """
    The App on acme/home, default branch `trunk`: its `.fact/project.yaml` once merged (None before).

    It also reaches acme/other, where it is not installed, and says each login's permission on the home.
    """

    project_yaml: str | None = None
    closed: list[str] = field(default_factory=list)
    granted: dict[str, str] = field(default_factory=lambda: dict(NEEDED))  # the App's permissions on the home
    archived: bool = False
    permissions: dict[str, str] = field(default_factory=dict)  # login -> its permission on the home

    async def app_info(self) -> _Info:
        return _Info("fact")

    async def reachable_repositories(self) -> list[str]:
        return [HOME, "acme/other"]

    def app_jwt(self) -> str:
        return "jwt"

    async def installation_token(self, full_name: str) -> _Token:
        if full_name != HOME:
            msg = f"the App is not installed on {full_name}"
            raise GitHubNotFoundError(msg, 404)
        return _Token("tok")

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == f"/repos/{HOME}":
            return httpx.Response(200, json={"full_name": HOME, "default_branch": "trunk", "archived": self.archived})
        if path == f"/repos/{HOME}/installation":
            return httpx.Response(200, json={"permissions": self.granted})
        if path == f"/repos/{HOME}/contents/.fact/project.yaml" and self.project_yaml is not None:
            return httpx.Response(200, text=self.project_yaml)
        prefix = f"/repos/{HOME}/collaborators/"
        if path.startswith(prefix) and (login := path.removeprefix(prefix).split("/")[0]) in self.permissions:
            return httpx.Response(200, json={"permission": self.permissions[login]})
        if request.method == "PATCH" and path.startswith(f"/repos/{HOME}/pulls/"):
            self.closed.append(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={"state": "closed"})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeHome:
    fake = FakeHome()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


class FakeTemporal(FakeRoute):
    """Start and terminate workflows, recording both."""

    def __init__(self) -> None:
        super().__init__()
        self.started: list[tuple[str, RunInput]] = []
        self.types: list[str] = []
        self.terminated: list[str] = []

    async def start_workflow(
        self,
        workflow_type: str,
        arg: RunInput,
        *,
        id: str,  # noqa: A002, ARG002
        task_queue: str,
        **_kwargs: object,
    ) -> None:
        self.types.append(workflow_type)
        self.started.append((task_queue, arg))

    def get_workflow_handle(self, workflow_id: str) -> FakeTemporal.Handle:
        return FakeTemporal.Handle(self, workflow_id)

    @dataclass
    class Handle:
        """A workflow's handle: terminating it is recorded."""

        temporal: FakeTemporal
        workflow_id: str

        async def terminate(self, reason: str) -> None:  # noqa: ARG002
            self.temporal.terminated.append(self.workflow_id)


@pytest.fixture
def temporal(app: FastAPI) -> FakeTemporal:
    fake = FakeTemporal()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    return fake
