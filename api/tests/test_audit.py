"""
The audit log (`docs/spec/access.md`, Factory admins reach everything, listed nowhere): every action records its actor.

Every `user`-class route that writes records through `fact.api.audit.record`, or is in `UNRECORDED` with why not;
a person's action records their user id, and `via: factory_admin` when they are a factory admin without a role on
the project; the service records nothing.
"""

from datetime import UTC, datetime
from http import HTTPStatus
from types import ModuleType
from typing import Any

import pytest
from fact.api import audit, organizations
from fact.api.app import create_app
from fact.api.auth import USER, AuthClass, mount
from fact.api.auth.guard import route_classes
from fact.api.auth.policy import signed_in
from fact.api.auth.session import COOKIE, Identity
from fact.core.access_models import ProjectAccess, User
from fact.core.audit_models import AuditEntry
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

# A `user` write route that records nothing, and why: each is a reviewed exception.
UNRECORDED = {
    "POST /api/v1/auth/logout": "signing out ends the person's own session: nothing of the factory changes",
    "POST /api/v1/auth/session": "signing in exchanges a token for a cookie: nothing of the factory changes",
    "POST /api/v1/notifications/{notification_id}/read": "opening an inbox item marks it read: a view, not an action",
    "POST /api/v1/runs/{run_id}/chat/read": "opening a chat marks it read for that person: a view, not an action",
    "POST /api/v1/projects/{project}/github/check": "reads what the GitHub App reaches: nothing changes",
    "POST /api/v1/projects/{project}/chat/prepare": "prepares a session ahead of the first message: no task, no run",
    "POST /api/v1/projects/{project}/edit/prepare": "prepares a session ahead of the first message: no task, no run",
    "POST /api/v1/runs/{run_id}/gates/{gate_id}/chat/prepare": "prepares a session ahead of the first message: no run",
    "POST /api/v1/projects/{project}/tasks/{key:path}/sync": "reads the task again into the mirror, a cache",
    "POST /api/v1/projects/{project}/onboarding/check": "reads the home's file again, as a push does: no person's edit",
    "POST /api/v1/account/devices": "a browser's own notifications: nothing of the factory changes",
    "PUT /api/v1/account/devices/{device_id}": "a browser's own notifications: nothing of the factory changes",
    "DELETE /api/v1/account/devices/{device_id}": "a browser's own notifications: nothing of the factory changes",
    "PUT /api/v1/account/views/{view_id}": "what a tab shows, for its person alone: a view, not an action",
    "DELETE /api/v1/account/views/{view_id}": "what a tab shows, for its person alone: a view, not an action",
}
READS = {"GET", "HEAD", "OPTIONS"}
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def records(endpoint: Any) -> bool:  # noqa: ANN401 - any route's endpoint
    """Whether the endpoint's own code calls `audit.record` (a module global named in its body)."""
    code, scope = endpoint.__code__, endpoint.__globals__
    modules = [scope.get(name) for name in code.co_names]
    return "record" in code.co_names and any(isinstance(m, ModuleType) and m is audit for m in modules)


def user_writes(app: FastAPI) -> dict[str, Any]:
    """Every `user` route of `app` that writes (not GET or HEAD), as `METHOD path`, with its endpoint."""
    return {
        f"{method} {ctx.path}": ctx.endpoint
        for included in app.routes
        for ctx in included.effective_route_contexts()
        if route_classes(ctx.dependencies) == [AuthClass.USER]
        for method in sorted((ctx.methods or set()) - READS)
    }


def unrecorded(app: FastAPI, allowed: dict[str, str]) -> list[str]:
    """Each `user` write route of `app` that neither records nor is in `allowed`."""
    return [name for name, endpoint in user_writes(app).items() if name not in allowed and not records(endpoint)]


def test_every_user_write_route_records_or_says_why_not(settings: Settings) -> None:
    app = create_app(settings)
    assert len(user_writes(app)) > len(UNRECORDED), "no user write route found"
    assert unrecorded(app, UNRECORDED) == []
    assert set(UNRECORDED) <= set(user_writes(app)), "an allowlisted route is gone: remove it from UNRECORDED"


def test_a_new_write_route_that_records_nothing_is_caught() -> None:
    router = APIRouter(dependencies=[USER])

    @router.post("/api/v1/things", dependencies=[signed_in()])
    async def make_thing() -> None: ...

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)  # API routes only
    mount(app, router)
    assert unrecorded(app, {}) == ["POST /api/v1/things"]
    assert unrecorded(app, {"POST /api/v1/things": "a reason"}) == []


class _Handle:
    async def cancel(self, **_kwargs: object) -> None: ...

    async def execute_update(self, *_args: object, **_kwargs: object) -> None: ...


class _Client:
    def get_workflow_handle(self, _workflow_id: str) -> _Handle:
        return _Handle()


class _Temporal:
    """A Temporal where every workflow takes a cancel and a gate answer."""

    async def client(self, namespace: str | None = None) -> _Client:  # noqa: ARG002 - every namespace alike
        return _Client()


async def _person(app: FastAPI, name: str, *, admin: bool, role: bool) -> dict[str, str]:
    """
    Add a user (a factory admin or not, with a role on `fact` or none); return the headers of their session.

    `fact` moves to the `default` organization: in a dev environment every project is internal, where no role counts.
    """
    async with app.state.sessions() as session, session.begin():
        user = User(supabase_id=name, factory_admin=admin, created_at=NOW)
        session.add(user)
        await session.flush()
        project = await session.scalar(select(Project).where(Project.name == "fact"))
        project.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        if role:
            now = datetime.now(UTC)  # a `member` row counts only while fresh (`access.max_age`)
            session.add(ProjectAccess(user_id=user.id, project_id=project.id, role="member", checked_at=now))
        cookie = app.state.auth.sessions.issue(Identity(user_id=user.id, supabase_id=user.supabase_id))
    return {"Cookie": f"{COOKIE}={cookie}", "Origin": "http://test"}


async def _run(client: AsyncClient) -> str:
    body = {"workflow_id": "wf-audit", "project": "fact", "task_key": "task:a", "workflow_type": "standard"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _entries(app: FastAPI) -> list[tuple[int, str | None, str, str]]:
    async with app.state.sessions() as session:
        rows = await session.scalars(select(AuditEntry).order_by(AuditEntry.id))
        return [(r.actor, r.via, r.action, r.subject) for r in rows]


@pytest.mark.parametrize(
    ("admin", "role", "via"),
    [(True, False, "factory_admin"), (False, True, None), (True, True, None)],
    ids=["admin-without-role", "member", "admin-and-member"],
)
async def test_a_person_s_stop_and_gate_answer_record_them(
    app: FastAPI, client: AsyncClient, *, admin: bool, role: bool, via: str | None
) -> None:
    app.state.temporal = _Temporal()
    run_id = await _run(client)
    headers = await _person(app, "ada", admin=admin, role=role)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as person:
        answered = await person.post(f"/api/v1/runs/{run_id}/gates/review-1", json={"decision": "approve"})
        stopped = await person.post(f"/api/v1/runs/{run_id}/stop", json={"reason": "enough"})

    assert (answered.status_code, stopped.status_code) == (HTTPStatus.OK, HTTPStatus.ACCEPTED), stopped.text
    async with app.state.sessions() as session:
        ada = await session.scalar(select(User.id).where(User.supabase_id == "ada"))
    assert await _entries(app) == [(ada, via, "gate.answer", run_id), (ada, via, "run.stop", run_id)]


async def test_the_service_records_no_actor(app: FastAPI, client: AsyncClient) -> None:
    app.state.temporal = _Temporal()
    run_id = await _run(client)

    stopped = await client.post(f"/api/v1/runs/{run_id}/stop", json={})

    assert stopped.status_code == HTTPStatus.ACCEPTED, stopped.text
    assert await _entries(app) == []


async def test_a_member_switching_a_schedule_off_and_on_is_recorded(app: FastAPI) -> None:
    key = "fact:fact/nightly"
    async with app.state.sessions() as session:
        session.add(MirroredTask(key=key, project="fact", title="Nightly", state="open", labels=[], cron="0 3 * * *"))
        await session.commit()
    headers = await _person(app, "ada", admin=False, role=True)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as person:
        off = await person.post(f"/api/v1/projects/fact/tasks/{key}/planned")
        on = await person.post(f"/api/v1/projects/fact/tasks/{key}/ready")

    assert (off.status_code, on.status_code) == (HTTPStatus.OK, HTTPStatus.OK), off.text
    async with app.state.sessions() as session:
        ada = await session.scalar(select(User.id).where(User.supabase_id == "ada"))
    assert await _entries(app) == [(ada, None, "task.planned", key), (ada, None, "task.ready", key)]
