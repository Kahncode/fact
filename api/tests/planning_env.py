"""
The planning tests' world: project `acme` names `chat` as its chat workflow; its pool `local` takes one run at a time.

Temporal is a fake that records each start and each cancel, and GitHub one that lists the work branch's open PRs and
deletes it. The helpers start a New task, Plan and Discard through the API and read what they left.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import httpx
import pytest
from fact.api.app import create_app
from fact.api.mirror import store
from fact.core.gates import SessionAck, WorkflowStatus
from fact.core.github import Installation, InstallationToken, github_client
from fact.core.github import app as github_app
from fact.core.models import RunOutputRow
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient, Response
from project_homes import home_contents, register_homes
from routing_env import FakeRoute
from run_start_env import Connection, write_config
from task_repo import NEXT, PROJECT, PROJECT_YAML, TASK_REPO, write

ISSUE = f"gh:{TASK_REPO}#{NEXT}"
MESSAGE = "Let people export their runs as CSV.\n\nOne file per project, from the Runs page."
PROPOSAL = {"create": [{"ref": "export", "title": "Export runs as CSV"}]}


class FakeTemporal(FakeRoute):
    """
    Accept every start (or raise `refuse` while it is set), recording its workflow type and input, each cancel and update.

    A status query answers the workflow's `statuses` entry, and fails for a workflow without one.

    A workflow's result is there at once, unless `ending` is set: then it waits for that event. `cancelling` is set at
    the first cancel, for a test to wait for it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.started: list[tuple[str, RunInput]] = []
        self.queues: list[str] = []  # each start's task queue, in order
        self.cancelled: list[tuple[str, str]] = []
        self.updates: list[tuple[str, object]] = []
        self.refuse: Exception | None = None
        self.ending: asyncio.Event | None = None
        self.cancelling = asyncio.Event()
        self.statuses: dict[str, WorkflowStatus] = {}  # what each workflow's status query answers; others fail
        self.queried: list[str] = []  # each workflow whose status was asked, in order

    async def start_workflow(
        self,
        wf_type: str,
        arg: RunInput,
        *,
        id: str,  # noqa: A002
        task_queue: str,
        **kwargs: object,
    ) -> None:
        del id, kwargs
        if self.refuse is not None:
            raise self.refuse
        self.started.append((wf_type, arg))
        self.queues.append(task_queue)

    def get_workflow_handle(self, workflow_id: str) -> FakeTemporal.Handle:
        return FakeTemporal.Handle(self, workflow_id)

    class Handle:
        """A workflow handle that records its cancel and returns its result once the workflow ends."""

        def __init__(self, fake: FakeTemporal, workflow_id: str) -> None:
            self.fake, self.workflow_id = fake, workflow_id

        async def cancel(self, *, reason: str) -> None:
            self.fake.cancelled.append((self.workflow_id, reason))
            self.fake.cancelling.set()

        async def execute_update(self, _name: str, action: object, **_kwargs: object) -> SessionAck:
            self.fake.updates.append((self.workflow_id, action))
            return SessionAck()

        async def query(self, _name: str, **_kwargs: object) -> WorkflowStatus:
            self.fake.queried.append(self.workflow_id)
            if self.workflow_id not in self.fake.statuses:
                msg = f"no status for {self.workflow_id}"
                raise RuntimeError(msg)
            return self.fake.statuses[self.workflow_id]

        async def result(self) -> None:
            if self.fake.ending is not None:
                await self.fake.ending.wait()


class FakeGitHub:
    """
    The App: answers `open_prs` for any PR list, and `closed`, unmerged, for one PR read by its number.

    Records each branch deleted (404 for a branch in `missing`).
    """

    def __init__(self) -> None:
        self.open_prs: list[dict] = []
        self.deleted: list[str] = []
        self.missing: set[str] = set()
        self.timing_out: str | None = None  # the method of the requests that time out

    async def installation_token(self, repo: str) -> InstallationToken:
        del repo
        return InstallationToken("ghs_fake", datetime.now(UTC) + timedelta(hours=1), Installation(7, "acme"))

    def api_client(self, token: str) -> httpx.AsyncClient:
        return github_client(token, api_url="https://api.github.test", transport=httpx.MockTransport(self._answer))

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if (served := home_contents(request)) is not None:
            return served
        if request.method == self.timing_out:
            msg = ""
            raise httpx.ReadTimeout(msg, request=request)
        if request.method == "GET":
            one = request.url.path.rpartition("/")[2].isdecimal()
            return httpx.Response(200, json={"state": "closed"} if one else self.open_prs)
        repo = request.url.path.removeprefix("/repos/").split("/git/")[0]
        if repo in self.missing:
            return httpx.Response(404, json={"message": "Reference does not exist"})
        self.deleted.append(request.url.path)
        return httpx.Response(204)


def planner_settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Configure `acme` with its chat workflow; the caller resets the settings once done."""
    planner = PROJECT_YAML + "workflows:\n  chat: chat\n"
    write(acme_home, {".fact/project.yaml": planner})
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    return Settings()


def fake_github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    """Return a `FakeGitHub` installed as the shared App."""
    fake = FakeGitHub()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


@asynccontextmanager
async def planning_app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    """Run the API with `temporal` as its Temporal client."""
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        await register_homes(settings, application.state.sessions)
        application.state.temporal = Connection(temporal)
        yield application


async def new_task(client: AsyncClient, message: str = MESSAGE) -> dict:
    response = await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": message})
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


async def plan(client: AsyncClient, key: str, message: str | None = None) -> Response:
    body = {"message": message} if message is not None else None
    return await client.post(f"/api/v1/projects/{PROJECT}/tasks/{key.replace('#', '%23')}/plan", json=body)


async def discard(client: AsyncClient, key: str) -> Response:
    return await client.post(f"/api/v1/projects/{PROJECT}/tasks/{key.replace('#', '%23')}/draft/discard")


async def add_output(app: FastAPI, run_id: str, key: str, data: dict) -> None:
    async with app.state.sessions() as session:
        session.add(RunOutputRow(run_id=run_id, key=key, output_type=key, data=data))
        await session.commit()


async def task_row(app: FastAPI, key: str) -> tuple[str, str | None, str | None]:
    """Return the task's state, close reason and body."""
    async with app.state.sessions() as session:
        row = await store.find(session, key)
        assert row is not None
        return row.state, row.close_reason, row.body
