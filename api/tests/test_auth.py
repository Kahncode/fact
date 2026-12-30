"""
Auth on every route: each declares one class, and none answers without a valid credential of a class it accepts.

The local provider's token is `service`; a pool token is `runner`.
"""

import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.api.app import create_app
from fact.api.auth import PUBLIC, USER, AuthClass, UnclassedRouteError, mount, pool_tokens
from fact.api.auth.guard import route_classes
from fact.api.auth.mounting import route_policies
from fact.api.auth.policy import PolicyType, factory_admin, public
from fact.api.auth.session import COOKIE
from fact.api.auth.sign_in import CODE_LIFETIME, create_code
from fact.api.route_policies import (
    REGENERATE_COMMAND,
    SNAPSHOT_PATH,
    differences,
    dump,
    live_table,
    read_snapshot,
)
from fact.core.local_auth import auth_headers, ensure_local_token
from fact.core.settings import AppEnv, Settings
from fastapi import APIRouter, FastAPI
from httpx import ASGITransport, AsyncClient
from people import admin_cookie, cookie_headers
from pydantic import SecretStr

AGENT_DOCS = {"/docs/agents/{version}/", "/docs/agents/{version}/{page}"}
PUBLIC_PATHS = {"/health", "/health/factory", "/api/v1/version", "/api/v1/temporal/jwks", *AGENT_DOCS}
MANY = 50  # fewer: the enumeration missed routes
OTHER_CLASSES = {AuthClass.USER: ["runner"], AuthClass.RUNNER: ["cookie"], AuthClass.SERVICE: ["cookie", "runner"]}


def app_routes(app: FastAPI) -> Iterator[tuple[str, str, list[AuthClass]]]:
    """Every route of the app as (method, path, the classes it declares); OPTIONS is implicit."""
    for route in app.routes:
        assert hasattr(route, "effective_route_contexts"), f"{route!r} is not an included API route"
        for ctx in route.effective_route_contexts():
            for method in sorted(ctx.methods or ()):
                if method != "OPTIONS":
                    yield method, ctx.path, route_classes(ctx.dependencies)


def test_every_route_declares_one_class_and_one_policy_and_only_health_version_the_jwks_and_the_agent_docs_are_public(
    settings: Settings,
) -> None:
    app = create_app(settings)
    routes = list(app_routes(app))
    assert len(routes) > MANY, "the routes were not found: FastAPI may have changed how it exposes them"
    unclassed = [(method, path, classes) for method, path, classes in routes if len(classes) != 1]
    assert unclassed == []
    public = {path for _, path, classes in routes if classes == [AuthClass.PUBLIC]}
    assert public == PUBLIC_PATHS
    policies = {
        (method, ctx.path): route_policies(ctx.dependant)
        for route in app.routes
        for ctx in route.effective_route_contexts()
        for method in ctx.methods or ()
    }
    assert [route for route, found in policies.items() if len(found) != 1] == []
    assert {path for (_, path), found in policies.items() if found[0].policy_type is PolicyType.PUBLIC} == PUBLIC_PATHS


def test_the_route_policies_match_the_committed_snapshot(settings: Settings) -> None:
    live = live_table(settings)
    assert differences(read_snapshot(), live) == [], f"run `{REGENERATE_COMMAND}` after an intended change"
    assert SNAPSHOT_PATH.read_text(encoding="utf-8") == dump(live)


def test_a_changed_policy_differs_from_the_snapshot() -> None:
    published = read_snapshot()
    loosened = [dict(e, policy="public") if e["path"] == "/api/v1/pools" else e for e in published]
    assert differences(published, loosened) == ["GET /api/v1/pools: user / factory_admin -> user / public"]


def test_a_router_with_a_route_without_a_class_or_a_policy_is_not_mounted() -> None:
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    router = APIRouter(prefix="/api/v1")

    @router.get("/classed", dependencies=[USER, factory_admin()])
    async def classed() -> None: ...

    @router.get("/unclassed", dependencies=[factory_admin()])
    async def unclassed() -> None: ...

    with pytest.raises(UnclassedRouteError, match="/api/v1/unclassed"):
        mount(app, router)
    twice = APIRouter(dependencies=[USER])
    twice.get("/both", dependencies=[PUBLIC, public()])(classed)
    with pytest.raises(UnclassedRouteError, match="2 auth classes"):
        mount(app, twice)
    unpoliced = APIRouter(dependencies=[USER])
    unpoliced.get("/unpoliced")(classed)
    with pytest.raises(UnclassedRouteError, match="/unpoliced declares 0 policies"):
        mount(app, unpoliced)
    assert app.routes == []


@pytest.fixture
async def anonymous(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with app.state.sessions() as session:
        app.state.runner_token = (await pool_tokens.create(session, "fact/docker", "tests")).token
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://localhost") as c:
        yield c


def _credentials(app: FastAPI, credential: str) -> dict[str, str]:
    """Return the headers of one credential, all valid: a cookie write comes from the API's own origin."""
    if credential == "runner":
        return {"Authorization": f"Bearer {app.state.runner_token}", "X-Fact-Machine-Id": "machine-1"}
    if credential == "cookie":
        return {"Cookie": f"{COOKIE}={app.state.auth.sessions.issue()}", "Origin": "http://localhost"}
    return {"Authorization": "Bearer not-the-token"} if credential == "wrong" else {}


def _admit_anonymous(app: FastAPI) -> set[tuple[str, str]]:
    """Return the routes whose policy lets a request without a credential through: public reads, the stream."""
    return {
        (method, ctx.path)
        for route in app.routes
        for ctx in route.effective_route_contexts()
        for method in ctx.methods or ()
        if any(p.admits_anonymous for p in route_policies(ctx.dependant))
    }


async def test_no_route_answers_without_a_valid_credential_of_its_class(app: FastAPI, anonymous: AsyncClient) -> None:
    open_to_anonymous = _admit_anonymous(app)
    answered = []
    for method, path, (cls,) in app_routes(app):
        if path in PUBLIC_PATHS:
            continue
        url = re.sub(r"\{[^}]+\}", "x", path)
        for credential in ["none", "wrong", *OTHER_CLASSES.get(cls, [])]:
            refused = {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}
            if credential == "none" and (method, path) in open_to_anonymous:
                refused.add(HTTPStatus.NOT_FOUND)  # project `x` is not public: it does not exist (`test_public`)
            response = await anonymous.request(method, url, headers=_credentials(app, credential), json={})
            if response.status_code not in refused:
                answered.append((method, path, credential, response.status_code))
    assert answered == []


async def test_a_pools_pause_takes_a_runner_of_that_pool_or_a_person_and_only_a_person_clears_it(
    app: FastAPI, anonymous: AsyncClient
) -> None:
    body = {"until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(), "reason": "five_hour 91%"}
    runner = _credentials(app, "runner")  # the runner's token is of project fact's pool, `fact/docker`
    cookie = cookie_headers(await admin_cookie(app), "http://localhost")  # a person: a factory admin
    async with app.state.sessions() as session:
        other = (await pool_tokens.create(session, "remote/docker", "tests")).token
    other_pool = {"Authorization": f"Bearer {other}", "X-Fact-Machine-Id": "machine-2"}

    assert (await anonymous.put("/api/v1/pools/fact/docker/pause", json=body)).status_code == HTTPStatus.UNAUTHORIZED
    put = await anonymous.put("/api/v1/pools/fact/docker/pause", json=body, headers=other_pool)
    assert put.status_code == HTTPStatus.FORBIDDEN
    assert (
        await anonymous.put("/api/v1/pools/fact/docker/pause", json=body, headers=runner)
    ).status_code == HTTPStatus.OK
    assert (
        await anonymous.put("/api/v1/pools/fact/docker/pause", json={"reason": "a person's"}, headers=cookie)
    ).status_code == HTTPStatus.OK  # a person's pause has no end
    assert (
        await anonymous.delete("/api/v1/pools/fact/docker/pause", headers=runner)
    ).status_code == HTTPStatus.FORBIDDEN
    cleared = await anonymous.delete("/api/v1/pools/fact/docker/pause", headers=cookie)
    assert cleared.status_code == HTTPStatus.NO_CONTENT


async def test_a_cookie_write_from_another_origin_is_refused(app: FastAPI, anonymous: AsyncClient) -> None:
    cookie = cookie_headers(await admin_cookie(app))
    assert (await anonymous.get("/api/v1/projects", headers=cookie)).status_code == HTTPStatus.OK
    pause = "/api/v1/projects/fact/pause"
    foreign = await anonymous.post(pause, headers={**cookie, "Origin": "https://evil.example"})
    assert foreign.status_code == HTTPStatus.FORBIDDEN
    assert (await anonymous.post(pause, headers=cookie)).status_code == HTTPStatus.FORBIDDEN  # no Origin
    same = await anonymous.post(pause, headers={**cookie, "Origin": "http://localhost"})
    assert same.status_code == HTTPStatus.OK


async def test_the_sign_in_code_works_once_then_the_cookie_signs_in(
    app: FastAPI, client: AsyncClient, anonymous: AsyncClient
) -> None:
    issued = await client.post("/api/v1/auth/local/codes")
    assert issued.status_code == HTTPStatus.CREATED
    path = issued.json()["path"]
    signed_in = await anonymous.get(path)
    assert signed_in.status_code == HTTPStatus.SEE_OTHER
    assert signed_in.headers["location"] == "/"
    cookie = signed_in.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert "secure" not in cookie  # on localhost only
    assert (await anonymous.get("/api/v1/notifications", params={"limit": 0})).status_code == HTTPStatus.OK
    nobody = {"auth_class": "user", "name": None, "author": "you", "email": None, "avatar_url": None, "provider": None}
    local = {
        **nobody,
        "factory_admin": True,
        "can_invite": False,
        "halt": None,
        "upgrade": None,
    }  # a local session has no account, and operates the factory
    read = (await anonymous.get("/api/v1/auth/session")).json()
    assert isinstance(read.pop("user_id"), int)  # the local sign-in's user row
    assert read == local
    anonymous.cookies.clear()
    assert (await anonymous.get(path)).status_code == HTTPStatus.UNAUTHORIZED  # used
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="https://fact.example") as remote:
        code, _ = await create_code(app.state.sessions)
        response = await remote.get(f"/auth/local?code={code}")
    assert "secure" in response.headers["set-cookie"].lower()


async def test_an_expired_sign_in_code_is_refused(app: FastAPI, anonymous: AsyncClient) -> None:
    long_ago = datetime.now(UTC) - CODE_LIFETIME - timedelta(seconds=1)
    code, _ = await create_code(app.state.sessions, now=long_ago)
    assert (await anonymous.get(f"/auth/local?code={code}")).status_code == HTTPStatus.UNAUTHORIZED


async def test_outside_dev_the_local_token_and_sign_in_do_not_exist(settings: Settings) -> None:
    ensure_local_token(settings)
    prod = create_app(settings.model_copy(update={"env": AppEnv.PRODUCTION}))
    async with prod.router.lifespan_context(prod):
        transport = ASGITransport(app=prod, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(settings)) as c:
            assert (await c.get("/api/v1/projects")).status_code == HTTPStatus.UNAUTHORIZED
            assert (await c.post("/api/v1/auth/local/codes")).status_code == HTTPStatus.NOT_FOUND


async def test_outside_dev_the_service_token_is_a_service_credential(settings: Settings) -> None:
    hosted = settings.model_copy(update={"env": AppEnv.PRODUCTION, "service_token": SecretStr("s" * 40)})
    prod = create_app(hosted)
    async with prod.router.lifespan_context(prod):
        transport = ASGITransport(app=prod, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(hosted)) as c:
            assert (await c.get("/api/v1/projects")).status_code == HTTPStatus.OK
