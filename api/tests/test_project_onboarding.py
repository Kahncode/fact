"""
New project's onboarding: the project `onboarding`, its factory task and run, activating it, abandoning it.

Registering needs `admin` on the home, read from GitHub then; a factory admin registers on any and sees every repository.
"""

from dataclasses import dataclass, field
from http import HTTPStatus

import httpx
import pytest
from fact.api import organizations
from fact.api.auth import pool_tokens
from fact.api.mirror.store import find
from fact.api.pools import members
from fact.api.projects import registry
from fact.core.activity_contract import workflow_queue
from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_PROJECT
from fact.core.github import GitHubNotFoundError, github_client
from fact.core.github import app as github_app
from fact.core.models import Project, Run, RunOutputRow
from fact.core.settings import Settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from routing_env import FakeRoute
from run_start_env import Connection
from sqlalchemy import select
from task_repo import PROJECT_YAML

NAME, HOME = "acme", "acme/home"  # PROJECT_YAML names acme/home, role `backend`
KEY = f"fact:{FACTORY_PROJECT}/onboard-{NAME}"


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
    permissions: dict[str, str] = field(default_factory=dict)  # login -> its permission on the home

    async def app_info(self) -> _Info:
        return _Info("fact")

    async def reachable_repositories(self) -> list[str]:
        return [HOME, "acme/other"]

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
            return httpx.Response(200, json={"full_name": HOME, "default_branch": "trunk"})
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
    """Start and terminate workflows, recording both; route every task to `onboard`, as the factory's hook does."""

    def __init__(self) -> None:
        super().__init__()
        self.route = lambda _task: "onboard"
        self.started: list[tuple[str, RunInput]] = []
        self.terminated: list[str] = []

    async def start_workflow(
        self,
        _type: str,
        arg: RunInput,
        *,
        id: str,  # noqa: A002, ARG002
        task_queue: str,
        **_kwargs: object,
    ) -> None:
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


async def _create(client: AsyncClient) -> dict:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()


@pytest.mark.usefixtures("github")
async def test_a_new_project_is_onboarding_with_a_run_of_the_factory_projects_task(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    created = await _create(client)

    assert (created["status"], created["task_key"], created["start_error"]) == ("onboarding", KEY, None)
    assert [(r["full_name"], r["default_branch"]) for r in created["repositories"]] == [(HOME, "trunk")]
    ((queue, spec),) = temporal.started
    assert (queue, spec.project, spec.subject, spec.task.type) == (
        workflow_queue(FACTORY_PROJECT),
        FACTORY_PROJECT,
        NAME,
        "onboard",
    )
    assert [(r.full_name, r.default_branch) for r in spec.repos] == [(HOME, "trunk")]
    async with app.state.sessions() as session:
        run = await session.get(Run, created["run_id"])
        factory = await session.scalar(select(Project).where(Project.name == FACTORY_PROJECT))
        assert run is not None
        assert factory is not None
        assert (run.project_id, run.task_key) == (factory.id, KEY)  # its cost counts on the factory
    onboarding = (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()
    assert (onboarding["task"]["state"], onboarding["run"]["id"]) == ("open", created["run_id"])
    assert onboarding["choices"]["runner_pool"] == "docker"  # New project's defaults: Connect a runner's `--type`
    assert onboarding["connect_pool"] == "default"  # its home has no `.fact/project.yaml`: the template's
    listed = {p["name"]: p["status"] for p in (await client.get("/api/v1/projects")).json()}
    assert listed[NAME] == "onboarding"
    detail = (await client.get(f"/api/v1/projects/{NAME}")).json()
    assert (detail["settings"], detail["settings_error"]) == (None, None)  # nothing of its `.fact/` is read


@pytest.mark.usefixtures("github")
async def test_a_start_that_fails_keeps_the_project_and_restart_starts_it(app: FastAPI, client: AsyncClient) -> None:
    created = await _create(client)  # no Temporal in tests

    assert created["run_id"] is None
    assert "Temporal" in created["start_error"]
    fake = FakeTemporal()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    restarted = await client.post("/api/v1/runs", json={"task_key": KEY})
    assert restarted.status_code == HTTPStatus.CREATED, restarted.text
    assert [spec.subject for _, spec in fake.started] == [NAME]


@pytest.mark.usefixtures("github", "temporal")
async def test_nothing_reads_an_onboarding_project_until_it_is_activated(
    app: FastAPI, client: AsyncClient, settings: Settings, github: FakeHome
) -> None:
    await _create(client)
    async with app.state.sessions() as session:  # a runner of the pool it will run on, `local` (PROJECT_YAML)
        token = (await pool_tokens.create(session, f"{NAME}/local", "pc")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}

    async def readers() -> list[set[str]]:
        async with app.state.sessions() as session:
            scheduled = {m.project for m in await members(settings, session)}
        runners = {p["name"] for p in (await client.get("/api/v1/runner/projects", headers=runner)).json()}
        return [{r.name for r in await registry(app.state.sessions)}, scheduled, runners]

    assert all(NAME not in names for names in await readers())  # the task sync, the scheduler, the runners
    assert (await client.post(f"/api/v1/projects/{NAME}/activate")).status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    github.project_yaml = PROJECT_YAML  # the onboarding PR merged
    activated = await client.post(f"/api/v1/projects/{NAME}/activate")

    assert activated.status_code == HTTPStatus.OK, activated.text
    assert activated.json()["status"] == "active"
    assert [(r["full_name"], r["role"]) for r in activated.json()["repositories"]] == [(HOME, "backend")]
    assert all(NAME in names for names in await readers())


async def test_abandon_stops_the_run_closes_its_pr_and_task_and_frees_the_name(
    app: FastAPI, client: AsyncClient, github: FakeHome, temporal: FakeTemporal
) -> None:
    created = await _create(client)
    pr = {"repo": HOME, "number": 3, "url": f"https://github.com/{HOME}/pull/3"}
    async with app.state.sessions() as session:
        session.add(
            RunOutputRow(
                run_id=created["run_id"], key="change_set", output_type="change_set", state="open", data={"prs": [pr]}
            )
        )
        await session.commit()

    abandoned = await client.post(f"/api/v1/projects/{NAME}/abandon", json={"close_pr": True})

    assert abandoned.status_code == HTTPStatus.OK, abandoned.text
    assert abandoned.json() == {
        "task_key": KEY,
        "stopped_run": created["run_id"],
        "closed_prs": [pr["url"]],
        "pr_errors": [],
    }
    assert (temporal.terminated, github.closed) == ([f"run-fact-_factory-onboard-{NAME}-1"], ["3"])
    async with app.state.sessions() as session:
        run = await session.get(Run, created["run_id"])
        assert run is not None
        assert (run.status, run.outcome) == ("finished", "stopped")
        assert await session.scalar(select(Project).where(Project.name == NAME)) is None
        task = await find(session, KEY)
        assert task is not None
        assert (task.state, task.close_reason) == ("closed", "not_planned")

    again = await _create(client)

    assert again["run_id"] is not None
    assert (await client.get(f"/api/v1/projects/{NAME}/onboarding")).json()["task"]["state"] == "open"


async def _as(app: FastAPI, cookie: str) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


@pytest.mark.usefixtures("temporal")
@pytest.mark.parametrize(
    ("permission", "status"),
    [("admin", HTTPStatus.CREATED), ("write", HTTPStatus.FORBIDDEN), (None, HTTPStatus.FORBIDDEN)],
)
async def test_registering_needs_admin_on_the_home(
    app: FastAPI, github: FakeHome, permission: str | None, status: HTTPStatus
) -> None:
    if permission is not None:
        github.permissions["ada"] = permission
    async with await _as(app, await person(app, "ada", login="ada")) as ada:
        created = await ada.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == status, created.text


@pytest.mark.usefixtures("temporal")
async def test_the_registrant_reads_lists_and_abandons_their_private_onboarding_project(
    app: FastAPI, github: FakeHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(organizations, "new_project_organization", lambda _s, _p: DEFAULT_ORGANIZATION)  # hosted
    github.permissions["ada"] = "admin"
    async with await _as(app, await person(app, "ada", login="ada")) as ada:
        created = await ada.post("/api/v1/projects", json={"name": NAME, "home": HOME})
        read = await ada.get(f"/api/v1/projects/{NAME}")
        onboarding = await ada.get(f"/api/v1/projects/{NAME}/onboarding")
        listed = await ada.get("/api/v1/projects")
        abandoned = await ada.post(f"/api/v1/projects/{NAME}/abandon", json={})
    assert created.json()["access"] == "admin"
    assert read.status_code == HTTPStatus.OK, read.text
    assert onboarding.status_code == HTTPStatus.OK, onboarding.text
    assert NAME in [p["name"] for p in listed.json()]
    assert abandoned.status_code == HTTPStatus.OK, abandoned.text


@pytest.mark.usefixtures("temporal")
async def test_a_factory_admin_registers_on_any_home_and_sees_every_repository(app: FastAPI, github: FakeHome) -> None:
    async with await _as(app, await person(app, "root", factory_admin=True)) as root:
        listed = await root.get("/api/v1/github/repositories")
        created = await root.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert [r["full_name"] for r in listed.json()["repositories"]] == [HOME, "acme/other"]
    assert created.status_code == HTTPStatus.CREATED, created.text
    assert github.permissions == {}  # never asked


async def test_a_person_sees_only_the_repositories_they_admin(app: FastAPI, github: FakeHome) -> None:
    github.permissions["ada"] = "admin"
    async with await _as(app, await person(app, "ada", login="ada")) as ada:
        listed = await ada.get("/api/v1/github/repositories")
    assert [r["full_name"] for r in listed.json()["repositories"]] == [HOME]
