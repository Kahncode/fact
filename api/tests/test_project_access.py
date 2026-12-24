"""
Project access read from GitHub (`docs/spec/access.md`, Access comes from GitHub, one way).

Read at sign-in, by webhooks and by the task sync, stored in `project_access`; no role anywhere still gets a session.

A production API with the test Supabase project (`supabase_env`), where `ada` signed in with GitHub, and a fake GitHub
(`access_github`) where `ada` has a role on `acme/app`, the home of project `app`.
"""

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import pytest
from access_github import AccessGitHub
from fact.api.auth.webhook import signature
from fact.api.project_access import effective_role
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.access_models import ProjectAccess, User
from fact.core.enums import AccessRole
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from sqlalchemy import select, update
from supabase_env import github_account, hosted_api, prod, token

HOME = "acme/app"
WEBHOOK_SECRET = "access-webhook-secret"  # noqa: S105
ADA = {"sub": "ada-supabase-id", "app_metadata": {"provider": "github", "providers": ["github"]}}
MALLORY = {"sub": "mallory-supabase-id", "app_metadata": {"provider": "github", "providers": ["github"]}}
BOB = {"sub": "bob-supabase-id", "app_metadata": {"provider": "github"}}
ACCOUNTS = {
    ADA["sub"]: github_account(101, "ada"),
    MALLORY["sub"]: github_account(202, "mallory"),
    BOB["sub"]: github_account(303, "bob"),
}
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> AccessGitHub:
    fake = AccessGitHub(private={HOME: True}, roles={(HOME, "ada"): "write"})
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(fake))
    return fake


@pytest.fixture
async def hosted(
    settings: Settings,
    github: AccessGitHub,  # noqa: ARG001 - serves the GitHub App before the API starts
) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    hosted = prod(settings, github_webhooks=True, github_webhook_secret=WEBHOOK_SECRET)
    async with hosted_api(hosted, accounts=ACCOUNTS) as (app, client):
        async with app.state.sessions() as session:
            session.add(Project(name="app", home_repo=HOME))
            await session.commit()
        yield app, client


async def _sign_in(client: AsyncClient, claims: dict[str, Any] = ADA) -> Any:  # noqa: ANN401
    return await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {token(**claims)}"})


async def _roles(app: FastAPI) -> dict[str, str]:
    """Ada's stored role on each project."""
    async with app.state.sessions() as session:
        query = (
            select(Project.name, ProjectAccess.role)
            .join(ProjectAccess, ProjectAccess.project_id == Project.id)
            .join(User, User.id == ProjectAccess.user_id)
            .where(User.github_login == "ada")
        )
        return dict((await session.execute(query)).all())  # type: ignore[arg-type]


async def _deliver(client: AsyncClient, event: str, delivery: str, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode()
    headers = {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": signature(WEBHOOK_SECRET, body),
        "Content-Type": "application/json",
    }
    assert (
        await client.post("/api/v1/github/webhook", content=body, headers=headers)
    ).status_code == HTTPStatus.ACCEPTED


@pytest.mark.parametrize(
    ("role", "private", "expected"),
    [
        ("admin", True, "admin"),
        ("maintain", True, "member"),
        ("write", True, "member"),
        ("read", True, "viewer"),
        ("read", False, None),  # everyone reads a public home: public access is the project's visibility
    ],
)
async def test_sign_in_stores_the_role_from_the_permission_on_the_home(
    hosted: tuple[FastAPI, AsyncClient],
    github: AccessGitHub,
    role: str,
    private: bool,  # noqa: FBT001
    expected: str | None,
) -> None:
    app, client = hosted
    github.private[HOME], github.roles[HOME, "ada"] = private, role
    response = await _sign_in(client)
    assert await _roles(app) == ({"app": expected} if expected else {})
    # a person with no role gets a session too, to register their first project: their account is the approval
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert (await client.get("/api/v1/auth/session")).json()["factory_admin"] is False  # no Admin entry


async def test_a_quiet_projects_owner_keeps_their_role_by_opening_the_ui(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    """The sync reads no role on a quiet project, and an old `member` or `admin` role stops counting."""
    app, client = hosted
    github.roles[HOME, "ada"] = "admin"
    await _sign_in(client)
    async with app.state.sessions() as session:
        await session.execute(update(ProjectAccess).values(checked_at=datetime.now(UTC) - timedelta(days=2)))
        await session.execute(update(Project).where(Project.name == "app").values(paused=True))
        await session.commit()
    assert (await client.get("/api/v1/projects/app")).status_code == HTTPStatus.NOT_FOUND

    await client.get("/api/v1/auth/session")

    assert (await client.get("/api/v1/projects/app")).json()["access"] == "admin"


async def test_an_account_without_a_github_identity_or_the_admin_flag_gets_no_session(
    hosted: tuple[FastAPI, AsyncClient],
) -> None:
    _, client = hosted
    response = await _sign_in(client, {"sub": "email-id", "app_metadata": {"provider": "email"}})
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert "set-cookie" not in response.headers


async def test_a_factory_admin_without_a_github_identity_gets_a_cookie_without_github_read(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    _, client = hosted
    admin = {
        "sub": "admin-id",
        "email": "admin@example.com",
        "app_metadata": {"provider": "email", "factory_admin": True},
    }
    response = await _sign_in(client, admin)
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert "set-cookie" in response.headers
    assert github.requests == []


async def test_the_github_login_comes_from_the_supabase_identity_never_from_user_metadata(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    app, client = hosted
    github.roles[HOME, "ada"] = "admin"
    # the person writes `user_metadata` (`supabase.auth.updateUser({data})`): naming ada there gains nothing
    spoofed = {**MALLORY, "user_metadata": {"user_name": "ada", "provider_id": "101"}}
    await _sign_in(client, spoofed)
    assert await _roles(app) == {}
    async with app.state.sessions() as session:
        mallory = await session.scalar(select(User).where(User.supabase_id == MALLORY["sub"]))
    assert mallory is not None
    assert (mallory.github_id, mallory.github_login) == (202, "mallory")


async def test_a_missing_permission_leaves_the_role_unresolved_never_granted(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    app, client = hosted
    github.roles[HOME, "ada"], github.refuse = "admin", True
    await _sign_in(client)
    assert await _roles(app) == {}


async def test_a_collaborator_removal_deletes_the_row_at_once_and_an_addition_reads_it_again(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    app, client = hosted
    await _sign_in(client)
    member = {"member": {"id": 101, "login": "ada"}, "repository": {"full_name": HOME}}
    del github.roles[HOME, "ada"]
    github.down = True  # the row goes with GitHub unreachable too: a removal never waits on it
    await _deliver(client, "member", "d-1", {"action": "removed", **member})
    assert await _roles(app) == {}
    github.down, github.roles[HOME, "ada"] = False, "admin"
    await _deliver(client, "member", "d-2", {"action": "added", **member})
    assert await _roles(app) == {"app": "admin"}


async def test_a_lost_removal_is_corrected_by_the_sync_once_the_row_is_past_the_ttl(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    app, client = hosted
    await _sign_in(client)
    del github.roles[HOME, "ada"]  # no delivery came
    state = app.state
    reads = github.permission_reads()
    await sync_pass(state.settings, state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    assert (await _roles(app), github.permission_reads()) == ({"app": "member"}, reads)  # fresh: not read
    past_ttl = datetime.now(UTC) - state.settings.access.ttl - timedelta(minutes=1)
    async with state.sessions() as session:
        await session.execute(update(ProjectAccess).values(checked_at=past_ttl))
        await session.commit()
    await sync_pass(state.settings, state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    assert await _roles(app) == {}


async def _age_rows(app: FastAPI) -> None:
    past_ttl = datetime.now(UTC) - app.state.settings.access.ttl - timedelta(minutes=1)
    async with app.state.sessions() as session:
        await session.execute(update(ProjectAccess).values(checked_at=past_ttl))
        await session.commit()


async def test_the_sync_reads_a_home_once_per_pass_and_stops_at_the_rate_floor(
    hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub
) -> None:
    app, client = hosted
    github.roles[HOME, "bob"] = "admin"
    await _sign_in(client)
    await _sign_in(client, BOB)
    state = app.state
    await _age_rows(app)
    homes, reads = github.home_reads(), github.permission_reads()
    report = await sync_pass(state.settings, state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    assert report.access is not None
    assert (len(report.access.resolved), github.home_reads() - homes, github.permission_reads() - reads) == (2, 1, 2)
    await _age_rows(app)
    github.rate_remaining, reads = 0, github.permission_reads()  # under `task_sync.rate_floor` once GitHub says so
    report = await sync_pass(state.settings, state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]
    assert report.access is not None
    assert (github.permission_reads() - reads, len(report.access.rate_floor), report.finished) == (1, 1, False)


async def test_an_access_check_never_calls_github(hosted: tuple[FastAPI, AsyncClient], github: AccessGitHub) -> None:
    _, client = hosted
    await _sign_in(client)
    github.down, seen = True, len(github.requests)
    assert (await client.get("/api/v1/projects/app/insights")).status_code == HTTPStatus.OK
    assert len(github.requests) == seen


@pytest.mark.parametrize(
    ("role", "age", "expected"),
    [
        (AccessRole.MEMBER, timedelta(hours=6), AccessRole.MEMBER),
        (AccessRole.MEMBER, timedelta(hours=6, seconds=1), None),  # fail closed: past `access.max_age`
        (AccessRole.ADMIN, timedelta(days=1), None),
        (AccessRole.VIEWER, timedelta(days=30), AccessRole.VIEWER),  # a viewer keeps its last known role
    ],
)
def test_a_member_or_admin_row_past_its_max_age_stops_counting(
    role: AccessRole, age: timedelta, expected: AccessRole | None
) -> None:
    row = ProjectAccess(user_id=1, project_id=1, role=role, checked_at=NOW - age)
    assert effective_role(row, NOW) == expected
