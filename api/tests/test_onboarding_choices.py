"""
New project's choices on the onboarding task, fact's labels at activation, and who acts on the onboarding run.

The run belongs to the factory project, but takes its access from its subject (`docs/spec/onboarding.md`, Onboarding a
project, Who acts on it): the registrant, the subject's admin with no role on `_factory`, answers its gates, stops and
restarts it; the subject's viewers read it; anyone else does not see it.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from http import HTTPStatus

import httpx
import pytest
from analytics_stub import StubPostHog
from fact.api import organizations
from fact.api.analytics import AnalyticsEvent
from fact.api.mirror.store import find
from fact.core.access_models import User
from fact.core.factory_project import DEFAULT_ORGANIZATION, FACTORY_PROJECT
from fact.core.gates import GateAnswer
from fact.core.models import Project
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from onboarding_env import HOME, KEY, NAME, FakeHome
from people import cookie_headers, person
from routing_env import FakeRoute
from run_start_env import Connection, finish
from sqlalchemy import select
from task_repo import PROJECT_YAML, TASK_REPO

CHOICES = {"task_source": "internal", "runner_pool": "local"}


@dataclass
class LabelledHome(FakeHome):
    """The home, whose issues are the tasks once merged: it records the labels created on it."""

    created: list[str] = field(default_factory=list)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{HOME}/labels":
            if request.method == "POST":
                self.created.append(request.content.decode())
                return httpx.Response(201, json={})
            return httpx.Response(200, json=[])
        return super()._handle(request)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> LabelledHome:
    fake = LabelledHome()
    fake.permissions["ada"] = "admin"  # the registrant
    monkeypatch.setattr("fact.core.github.app.shared_app", lambda _settings=None: fake)
    monkeypatch.setattr(organizations, "new_project_organization", lambda _s, _p: DEFAULT_ORGANIZATION)  # hosted
    return fake


class FakeTemporal(FakeRoute):
    """Start workflows, take gate answers and cancels, recording each; route every task to `onboard`."""

    def __init__(self) -> None:
        super().__init__()
        self.route = lambda _task: "onboard"
        self.started: list[RunInput] = []
        self.answers: list[GateAnswer] = []
        self.cancelled: list[str] = []

    async def start_workflow(self, _type: str, arg: RunInput, **_kwargs: object) -> None:
        self.started.append(arg)

    def get_workflow_handle(self, workflow_id: str) -> FakeTemporal.Handle:
        return FakeTemporal.Handle(self, workflow_id)

    @dataclass
    class Handle:
        """A workflow's handle: its gate answers and its cancel are recorded."""

        temporal: FakeTemporal
        workflow_id: str

        async def execute_update(self, _name: str, answer: GateAnswer, **_kwargs: object) -> None:
            self.temporal.answers.append(answer)

        async def cancel(self, *, reason: str) -> None:  # noqa: ARG002
            self.temporal.cancelled.append(self.workflow_id)


@pytest.fixture
def temporal(app: FastAPI) -> FakeTemporal:
    fake = FakeTemporal()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    return fake


@pytest.fixture
async def ada(app: FastAPI, github: LabelledHome) -> AsyncIterator[AsyncClient]:  # noqa: ARG001 - her admin on it
    async with _as(app, await person(app, "ada", login="ada")) as client:
        yield client


def _as(app: FastAPI, cookie: str) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


async def _register(ada: AsyncClient, choices: dict | None = None) -> str:
    body = {"name": NAME, "home": HOME, **({"choices": choices} if choices is not None else {})}
    created = await ada.post("/api/v1/projects", json=body)
    assert created.status_code == HTTPStatus.CREATED, created.text
    return created.json()["run_id"]


async def test_the_choices_are_stored_on_the_task_and_every_run_of_it_takes_them(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = await _register(ada, CHOICES)
    await finish(client, run_id, "stopped")

    restarted = await ada.post(f"/api/v1/projects/{NAME}/onboarding/restart")

    assert restarted.status_code == HTTPStatus.CREATED, restarted.text
    assert [spec.onboarding_choices for spec in temporal.started] == [CHOICES, CHOICES]  # Restart reuses them
    async with app.state.sessions() as session:
        task = await find(session, KEY)
        assert task is not None
        assert task.onboarding_choices == CHOICES


async def test_without_choices_new_projects_defaults_are_stored(ada: AsyncClient, temporal: FakeTemporal) -> None:
    await _register(ada)

    assert temporal.started[0].onboarding_choices == {"task_source": "github", "runner_pool": "docker"}


@pytest.mark.parametrize(
    "choice",
    [
        {"repositories": [{"full_name": "acme/lib"}]},  # one repository per project
        {"merging": "merge"},  # how it merges and which agent it runs are the stock workflows'
        {"harness": "codex"},
    ],
)
async def test_choices_new_project_does_not_offer_are_refused(ada: AsyncClient, choice: dict[str, object]) -> None:
    body = {"name": NAME, "home": HOME, "choices": choice}

    refused = await ada.post("/api/v1/projects", json=body)

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.usefixtures("temporal")
async def test_activating_a_project_whose_tasks_are_github_issues_creates_facts_labels(
    client: AsyncClient, ada: AsyncClient, github: LabelledHome
) -> None:
    await _register(ada)
    github.project_yaml = PROJECT_YAML.replace(TASK_REPO, HOME)  # merged: the home's issues are the tasks

    activated = await client.post(f"/api/v1/projects/{NAME}/activate")

    assert activated.status_code == HTTPStatus.OK, activated.text
    assert any('"fact:ready"' in body for body in github.created)


async def test_the_registrant_answers_the_onboarding_gate_and_stops_the_run(
    app: FastAPI, ada: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id = await _register(ada)
    async with _as(app, await person(app, "vic", {NAME: "viewer"})) as vic:
        viewed = await vic.get(f"/api/v1/runs/{run_id}")
        viewer_answer = await vic.post(f"/api/v1/runs/{run_id}/gates/review", json={"decision": "approve"})
        viewer_stop = await vic.post(f"/api/v1/runs/{run_id}/stop", json={})
        viewer_restart = await vic.post(f"/api/v1/projects/{NAME}/onboarding/restart")
    async with _as(app, await person(app, "eve")) as eve:
        unseen = await eve.get(f"/api/v1/runs/{run_id}")
        stranger_answer = await eve.post(f"/api/v1/runs/{run_id}/gates/review", json={"decision": "approve"})

    answered = await ada.post(f"/api/v1/runs/{run_id}/gates/review", json={"decision": "approve"})
    stopped = await ada.post(f"/api/v1/runs/{run_id}/stop", json={"reason": "later"})

    assert viewed.status_code == HTTPStatus.OK, viewed.text  # its viewers read it
    statuses = [viewer_answer.status_code, viewer_stop.status_code, viewer_restart.status_code]
    assert statuses == [HTTPStatus.FORBIDDEN] * 3
    assert (unseen.status_code, stranger_answer.status_code) == (HTTPStatus.NOT_FOUND, HTTPStatus.NOT_FOUND)
    assert answered.status_code == HTTPStatus.OK, answered.text
    assert stopped.status_code == HTTPStatus.ACCEPTED, stopped.text
    assert [a.gate_id for a in temporal.answers] == ["review"]
    assert temporal.cancelled == [f"run-fact-_factory-onboard-{NAME}-1"]


async def _user_and_project(app: FastAPI, login: str) -> tuple[str, str]:
    async with app.state.sessions() as session:
        user_id = await session.scalar(select(User.id).where(User.supabase_id == login))
        project_id = await session.scalar(select(Project.id).where(Project.name == NAME))
    return str(user_id), str(project_id)


async def test_new_project_sends_project_registered_with_its_choices_and_run_started_by_its_registrant(
    app: FastAPI, ada: AsyncClient, posthog: StubPostHog, temporal: FakeTemporal
) -> None:
    run_id = await _register(ada, CHOICES)

    ada_id, project_id = await _user_and_project(app, "ada")
    registered = posthog.one(AnalyticsEvent.PROJECT_REGISTERED)
    assert (registered.person, registered.groups, registered.properties) == (
        ada_id,
        {"project": project_id},
        CHOICES,
    )
    started = posthog.one(AnalyticsEvent.RUN_STARTED)
    async with app.state.sessions() as session:
        factory_id = await session.scalar(select(Project.id).where(Project.name == FACTORY_PROJECT))
    assert (started.person, started.groups) == (ada_id, {"project": str(factory_id)})  # the run is the factory's
    assert started.properties == {
        "run_id": run_id,
        "trigger": "manual",
        "workflow": "onboard",
        "pool_type": "runners",
        "dry": False,
    }
    assert len(temporal.started) == 1


@pytest.mark.usefixtures("temporal")
async def test_activation_sends_project_activated_once_for_its_registrant(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, github: LabelledHome, posthog: StubPostHog
) -> None:
    await _register(ada, CHOICES)
    github.project_yaml = PROJECT_YAML.replace(TASK_REPO, HOME)

    first = await client.post(f"/api/v1/projects/{NAME}/activate")  # the onboard workflow, as the service
    again = await client.post(f"/api/v1/projects/{NAME}/activate")  # its repositories recorded again

    assert (first.status_code, again.status_code) == (HTTPStatus.OK, HTTPStatus.OK)
    ada_id, project_id = await _user_and_project(app, "ada")
    activated = posthog.one(AnalyticsEvent.PROJECT_ACTIVATED)
    assert (activated.person, activated.groups) == (ada_id, {"project": project_id})
    assert {k: activated.properties[k] for k in CHOICES} == CHOICES
    assert isinstance(activated.properties["seconds_since_registered"], int)
