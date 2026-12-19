"""
API tokens (`docs/spec/access.md`, API tokens): a person's key for their programs, shown once and stored hashed.

A token is its person, read again on every call; what each one may do on every route is the route matrix's
(`test_route_matrix`, the `token_*` callers). Project `fact` of the test settings is private, in the default
organization here so roles on it count.
"""

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.api import audit, organizations
from fact.api.auth import api_tokens
from fact.api.auth.access import Principal, TokenGrant, Viewer
from fact.core.access_models import ProjectAccess, User
from fact.core.audit_models import AuditEntry
from fact.core.auth_models import ApiToken
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from sqlalchemy import delete, select
from structlog.testing import capture_logs

ORIGIN = "http://test"
TOKENS = "/api/v1/account/api-tokens"
T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
async def _hosted(app: FastAPI) -> None:
    """Put project `fact` in the default organization, as hosted: in a dev environment every project is internal."""
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == "fact"))
        assert row is not None
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]


@pytest.fixture
async def anyone(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Return a client with no credential of its own: each request sends its headers."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url=ORIGIN) as found:
        yield found


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _user_id(app: FastAPI, name: str) -> int:
    async with app.state.sessions() as session:
        found = await session.scalar(select(User.id).where(User.supabase_id == name))
    assert found is not None
    return found


async def _made(app: FastAPI, name: str, *, now: datetime | None = None) -> str:
    async with app.state.sessions() as session:
        user_id = await _user_id(app, name)
        created = await api_tokens.create(session, user_id, "script", write=True, admin=False, days=30, now=now)
        await session.commit()
    return created.token


async def test_a_token_is_shown_once_acts_as_its_person_and_is_refused_once_revoked(
    app: FastAPI, anyone: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    me = cookie_headers(await person(app, "ada", {"fact": "viewer"}), ORIGIN)
    caplog.set_level(logging.DEBUG)
    with capture_logs() as logs:
        created = await anyone.post(TOKENS, json={"name": "diagnosis", "days": 30}, headers=me)
    assert created.status_code == HTTPStatus.CREATED, created.text
    token, record = created.json()["token"], created.json()["record"]
    assert token.startswith(api_tokens.PREFIX)
    assert (record["write"], record["admin"], record["expired"]) == (False, False, False)
    listed = await anyone.get(TOKENS, headers=me)
    assert listed.json() == {"tokens": [record], "admin_offered": False}
    async with app.state.sessions() as session:
        (row,) = await session.scalars(select(ApiToken))
        (entry,) = await session.scalars(select(AuditEntry))
    assert row.token_hash == api_tokens.token_hash(token)
    stored = f"{row.name} {row.token_hash} {entry.subject} {entry.detail}"
    assert all(token not in text for text in (listed.text, stored, str(logs), caplog.text))

    assert (await anyone.get("/api/v1/projects/fact", headers=_bearer(token))).status_code == HTTPStatus.OK
    assert (await anyone.delete(f"{TOKENS}/{record['id']}", headers=me)).status_code == HTTPStatus.NO_CONTENT
    assert (await anyone.get("/api/v1/projects/fact", headers=_bearer(token))).status_code == HTTPStatus.UNAUTHORIZED
    assert (await anyone.get(TOKENS, headers=me)).json()["tokens"] == []


async def test_unknown_and_expired_tokens_are_refused_and_an_expired_one_stays_listed(
    app: FastAPI, anyone: AsyncClient
) -> None:
    me = cookie_headers(await person(app, "ada", {"fact": "member"}))
    expired = await _made(app, "ada", now=datetime.now(UTC) - timedelta(days=31))
    for token in (expired, api_tokens.PREFIX + "unknown"):
        response = await anyone.get("/api/v1/projects/fact", headers=_bearer(token))
        assert response.status_code == HTTPStatus.UNAUTHORIZED
    (listed,) = (await anyone.get(TOKENS, headers=me)).json()["tokens"]
    assert listed["expired"] is True


async def test_a_role_lost_on_the_project_is_lost_to_the_token_at_its_next_call(
    app: FastAPI, anyone: AsyncClient
) -> None:
    await person(app, "ada", {"fact": "member"})
    token = await _made(app, "ada")
    assert (await anyone.get("/api/v1/projects/fact", headers=_bearer(token))).status_code == HTTPStatus.OK
    async with app.state.sessions() as session, session.begin():
        await session.execute(delete(ProjectAccess).where(ProjectAccess.user_id == await _user_id(app, "ada")))
    assert (await anyone.get("/api/v1/projects/fact", headers=_bearer(token))).status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize(("role", "offered"), [("member", False), ("admin", True)])
async def test_admin_is_offered_and_made_only_for_a_person_with_an_admin_right(
    app: FastAPI, anyone: AsyncClient, role: str, *, offered: bool
) -> None:
    me = cookie_headers(await person(app, "ada", {"fact": role}), ORIGIN)
    assert (await anyone.get(TOKENS, headers=me)).json()["admin_offered"] is offered
    made = await anyone.post(TOKENS, json={"name": "ops", "write": True, "admin": True}, headers=me)
    assert made.status_code == (HTTPStatus.CREATED if offered else HTTPStatus.FORBIDDEN)


async def test_a_person_revokes_only_their_own_tokens(app: FastAPI, anyone: AsyncClient) -> None:
    await person(app, "ada")
    theirs = cookie_headers(await person(app, "bob"), ORIGIN)
    await _made(app, "ada")
    async with app.state.sessions() as session:
        token_id = await session.scalar(select(ApiToken.id))
    assert (await anyone.delete(f"{TOKENS}/{token_id}", headers=theirs)).status_code == HTTPStatus.NOT_FOUND


async def test_an_audit_entry_of_a_write_with_a_token_names_the_person_and_the_token(app: FastAPI) -> None:
    await person(app, "ada")
    user_id = await _user_id(app, "ada")
    viewer = Viewer(Principal.USER, user_id=user_id, token=TokenGrant(7, "nightly", write=True, admin=False))
    async with app.state.sessions() as session:
        await audit.record(session, viewer, "run.stop", "r-1", detail={"reason": "night"})
        await session.commit()
        (entry,) = await session.scalars(select(AuditEntry))
    assert entry.actor == user_id
    assert entry.detail == {"reason": "night", "api_token": {"id": 7, "name": "nightly"}}


async def test_last_used_moves_at_most_every_touch_interval(app: FastAPI) -> None:
    await person(app, "ada")
    token = await _made(app, "ada", now=T0)
    for at in (T0, T0 + timedelta(seconds=29), T0 + api_tokens.TOUCH_EVERY):
        assert await api_tokens.use(app.state.sessions, token, now=at) is not None
    async with app.state.sessions() as session:
        used = await session.scalar(select(ApiToken.last_used_at))
    assert api_tokens.aware(used) == T0 + api_tokens.TOUCH_EVERY
