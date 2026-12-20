"""The onboarding tests' world: the App on the new project's home and a Temporal that records its workflows."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from types import SimpleNamespace

import httpx
import pytest
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.types import RunInput
from fastapi import FastAPI
from routing_env import FakeRoute
from run_start_env import Connection
from temporalio.client import Schedule, ScheduleUpdate
from temporalio.service import RPCError, RPCStatusCode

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
    schedules: dict[str, str] = field(default_factory=dict)  # `.fact/schedules/`: file name -> its text
    schedules_down: bool = False  # reading `.fact/schedules/` fails
    schedule_reads: int = 0  # how many times `.fact/schedules/` was listed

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
        if path.startswith(f"/repos/{HOME}/contents/"):
            return self._contents(path.removeprefix(f"/repos/{HOME}/contents/"))
        prefix = f"/repos/{HOME}/collaborators/"
        if path.startswith(prefix) and (login := path.removeprefix(prefix).split("/")[0]) in self.permissions:
            return httpx.Response(200, json={"permission": self.permissions[login]})
        if request.method == "PATCH" and path.startswith(f"/repos/{HOME}/pulls/"):
            self.closed.append(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={"state": "closed"})
        return httpx.Response(404, json={"message": "Not Found"})

    def _contents(self, path: str) -> httpx.Response:
        if path == ".fact/project.yaml" and self.project_yaml is not None:
            return httpx.Response(200, text=self.project_yaml)
        if path.startswith(".fact/schedules"):
            return self._schedules(path.removeprefix(".fact/schedules"))
        return httpx.Response(404, json={"message": "Not Found"})

    def _schedules(self, rest: str) -> httpx.Response:
        if self.schedules_down:
            return httpx.Response(502, json={"message": "Bad Gateway"})
        if rest == "":
            self.schedule_reads += 1
            listing = [{"name": name, "type": "file"} for name in self.schedules]
            return httpx.Response(200, json=listing) if listing else httpx.Response(404, json={"message": "Not Found"})
        text = self.schedules.get(rest.removeprefix("/"))
        return (
            httpx.Response(200, text=text) if text is not None else httpx.Response(404, json={"message": "Not Found"})
        )


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeHome:
    fake = FakeHome()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


class FakeSchedules:
    """Temporal's Schedules, kept in `schedules` by id; with `schedules_down`, every Schedule call fails."""

    def __init__(self) -> None:
        super().__init__()
        self.schedules: dict[str, Schedule] = {}
        self.schedules_down = False

    def _schedules_up(self) -> None:
        if self.schedules_down:
            msg = "Temporal is unavailable"
            raise RPCError(msg, RPCStatusCode.UNAVAILABLE, b"")

    async def create_schedule(self, schedule_id: str, schedule: Schedule, **_kwargs: object) -> None:
        self._schedules_up()
        self.schedules[schedule_id] = schedule

    async def list_schedules(self) -> AsyncIterator[SimpleNamespace]:
        self._schedules_up()

        async def listed() -> AsyncIterator[SimpleNamespace]:
            for schedule_id in list(self.schedules):
                yield SimpleNamespace(id=schedule_id)

        return listed()

    def get_schedule_handle(self, schedule_id: str) -> FakeSchedules.ScheduleHandle:
        return FakeSchedules.ScheduleHandle(self, schedule_id)

    @dataclass
    class ScheduleHandle:
        """A Schedule's handle: describing, replacing and deleting it act on `schedules`."""

        temporal: FakeSchedules
        schedule_id: str

        async def describe(self) -> SimpleNamespace:
            self.temporal._schedules_up()  # noqa: SLF001 - the fake's own
            if self.schedule_id not in self.temporal.schedules:
                msg = "not found"
                raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")
            return SimpleNamespace(schedule=self.temporal.schedules[self.schedule_id])

        async def update(self, replace: object) -> None:
            update: ScheduleUpdate = replace(None)  # type: ignore[operator]
            self.temporal.schedules[self.schedule_id] = update.schedule

        async def delete(self) -> None:
            self.temporal.schedules.pop(self.schedule_id, None)


class FakeTemporal(FakeSchedules, FakeRoute):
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
