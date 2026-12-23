# ruff: noqa: F811 - fixtures imported from onboarding_env by name
"""New project's choices: those it does not offer refused, fact's labels once the project is live, its product events."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from http import HTTPStatus

import httpx
import pytest
from analytics_stub import StubPostHog
from fact.api import organizations
from fact.api.analytics import AnalyticsEvent
from fact.api.onboarding_activation import activate_waiting
from fact.core.access_models import User
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from onboarding_env import HOME, NAME, FakeHome, FakeTemporal, temporal  # noqa: F401 - fixtures
from people import cookie_headers, person
from sqlalchemy import select
from task_repo import PROJECT_YAML, TASK_REPO

CHOICES = {"task_source": "internal"}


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


@pytest.fixture
async def ada(app: FastAPI, github: LabelledHome) -> AsyncIterator[AsyncClient]:  # noqa: ARG001 - her admin on it
    async with _as(app, await person(app, "ada", login="ada")) as client:
        yield client


def _as(app: FastAPI, cookie: str) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


async def _register(ada: AsyncClient, choices: dict | None = None) -> None:
    body = {"name": NAME, "home": HOME, **({"choices": choices} if choices is not None else {})}
    created = await ada.post("/api/v1/projects", json=body)
    assert created.status_code == HTTPStatus.CREATED, created.text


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
async def test_going_live_with_github_issues_as_the_tasks_creates_facts_labels(
    app: FastAPI, ada: AsyncClient, github: LabelledHome
) -> None:
    await _register(ada)
    github.project_yaml = PROJECT_YAML.replace(TASK_REPO, HOME)  # merged: the home's issues are the tasks

    assert await activate_waiting(app.state) == [NAME]

    assert any('"fact:ready"' in body for body in github.created)


async def _user_and_project(app: FastAPI, login: str) -> tuple[str, str]:
    async with app.state.sessions() as session:
        user_id = await session.scalar(select(User.id).where(User.supabase_id == login))
        project_id = await session.scalar(select(Project.id).where(Project.name == NAME))
    return str(user_id), str(project_id)


async def test_new_project_sends_project_registered_with_its_choices_and_starts_no_run(
    app: FastAPI, ada: AsyncClient, posthog: StubPostHog, temporal: FakeTemporal
) -> None:
    await _register(ada, CHOICES)

    ada_id, project_id = await _user_and_project(app, "ada")
    registered = posthog.one(AnalyticsEvent.PROJECT_REGISTERED)
    assert (registered.person, registered.groups, registered.properties) == (
        ada_id,
        {"project": project_id},
        {"task_source": "internal"},
    )
    assert temporal.started == []


@pytest.mark.usefixtures("temporal")
async def test_activation_sends_project_activated_once_for_its_registrant(
    app: FastAPI, ada: AsyncClient, github: LabelledHome, posthog: StubPostHog
) -> None:
    await _register(ada, CHOICES)
    github.project_yaml = PROJECT_YAML.replace(TASK_REPO, HOME)

    first, again = await activate_waiting(app.state), await activate_waiting(app.state)

    assert (first, again) == ([NAME], [])
    ada_id, project_id = await _user_and_project(app, "ada")
    activated = posthog.one(AnalyticsEvent.PROJECT_ACTIVATED)
    assert (activated.person, activated.groups) == (ada_id, {"project": project_id})
    assert activated.properties["task_source"] == "internal"
    assert isinstance(activated.properties["seconds_since_registered"], int)
