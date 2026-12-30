"""
Hosted sign-in: a Supabase Auth JWT, verified against a test JWKS, is exchanged once for the session cookie.

The factory runs as in production (no local provider), with a session secret and a Supabase project URL; the JWKS
is served by an `httpx.MockTransport`, so no Supabase is reached.
"""

import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from http import HTTPStatus

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fact.api.auth.authenticator import AuthConfigError, authenticator
from fact.api.auth.session import COOKIE, Identity
from fact.core.access_models import User
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import AsyncClient
from people import cookie_headers, person
from supabase_env import ISSUER, KID, SECRET, hosted_api, prod, token


def _hs256() -> str:
    now = int(time.time())
    claims = {"sub": "user-1", "aud": "authenticated", "iss": ISSUER, "exp": now + 3600}
    return jwt.encode(claims, SECRET * 2, algorithm="HS256", headers={"kid": KID})


@pytest.fixture
async def hosted(settings: Settings) -> AsyncIterator[tuple[AsyncClient, list[str]]]:
    """Run a production API whose verifier reads the test JWKS; yield its client and the JWKS URLs fetched."""
    fetched: list[str] = []
    async with hosted_api(prod(settings), fetched) as (_, client):
        yield client, fetched


async def test_a_valid_jwt_gets_the_session_cookie_that_signs_later_calls_in_as_its_user(
    hosted: tuple[AsyncClient, list[str]],
) -> None:
    client, fetched = hosted
    assert (await client.get("/api/v1/auth/session")).status_code == HTTPStatus.UNAUTHORIZED
    github = {
        "email": "ada@example.com",
        "user_metadata": {"full_name": "Ada Lovelace", "avatar_url": "https://avatars.example/ada.png"},
        "app_metadata": {"provider": "github", "factory_admin": True},
    }
    response = await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {token(**github)}"})
    assert response.status_code == HTTPStatus.NO_CONTENT
    cookie = response.headers["set-cookie"].lower()
    assert all(attribute in cookie for attribute in ["httponly", "secure", "samesite=strict"])
    assert fetched == [f"{ISSUER}/.well-known/jwks.json"]
    assert (await client.get("/api/v1/projects")).status_code == HTTPStatus.OK
    read = (await client.get("/api/v1/auth/session")).json()
    assert isinstance(read.pop("user_id"), int)  # fact's id of the person, the UI's analytics person
    assert read == {
        "auth_class": "user",
        "name": "Ada Lovelace",
        "author": "factory admin",
        "email": "ada@example.com",
        "avatar_url": "https://avatars.example/ada.png",
        "provider": "github",
        "factory_admin": True,
        "can_invite": False,
        "halt": None,
        "upgrade": None,
    }  # who signed in, carried in the signed cookie
    await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {token()}"})
    assert len(fetched) == 1  # the key set is kept


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: token(iat=int(time.time()) + 10, nbf=int(time.time()) + 10), id="issued just ahead"),
        pytest.param(lambda: token(exp=int(time.time()) - 10), id="expired just now"),
    ],
)
async def test_a_jwt_from_a_clock_a_few_seconds_off_still_signs_in(
    hosted: tuple[AsyncClient, list[str]], token: Callable[[], str]
) -> None:
    client, _ = hosted
    response = await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {token()}"})
    assert response.status_code == HTTPStatus.NO_CONTENT


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: token(exp=int(time.time()) - 120), id="expired"),
        pytest.param(lambda: token(iss="https://other.supabase.co/auth/v1"), id="another issuer"),
        pytest.param(lambda: token(aud="anon"), id="another audience"),
        pytest.param(lambda: token(key=ec.generate_private_key(ec.SECP256R1())), id="another key"),
        pytest.param(lambda: token(kid="unknown"), id="unknown key id"),
        pytest.param(_hs256, id="a shared secret"),
        pytest.param(lambda: "not-a-jwt", id="garbage"),
    ],
)
async def test_a_jwt_that_is_not_valid_for_the_project_is_refused(
    hosted: tuple[AsyncClient, list[str]], token: Callable[[], str]
) -> None:
    client, _ = hosted
    response = await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {token()}"})
    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert "set-cookie" not in response.headers


async def test_logout_clears_the_cookie(hosted: tuple[AsyncClient, list[str]]) -> None:
    client, _ = hosted
    await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {token()}"})
    response = await client.post("/api/v1/auth/logout", headers={"Origin": "https://fact.example"})
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert response.headers["set-cookie"].startswith(f'{COOKIE}=""')
    assert COOKIE not in client.cookies
    assert (await client.get("/api/v1/auth/session")).status_code == HTTPStatus.UNAUTHORIZED


@pytest.fixture
async def factory(settings: Settings) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    """Run a production API with the test Supabase project; yield it and its client."""
    async with hosted_api(prod(settings)) as (app, client):
        yield app, client


async def _stale(app: FastAPI, case: str) -> str:
    """Return a validly signed, unexpired cookie that names no known account, as `case` says how."""
    async with app.state.sessions() as session, session.begin():
        other = User(supabase_id="sb-root", factory_admin=True, created_at=datetime.now(UTC))
        session.add(other)
        await session.flush()
    identity = {
        "no identity": Identity(),  # issued before the cookie carried who signed in
        "no user id": Identity(supabase_id="sb-ada"),
        "no account": Identity(user_id=other.id),  # issued before the cookie carried the account
        "no users row": Identity(user_id=other.id + 1000, supabase_id="sb-ada"),
        "another account's row": Identity(user_id=other.id, supabase_id="sb-ada"),  # a recreated `users` table
    }[case]
    return app.state.auth.sessions.issue(identity)


STALE = ["no identity", "no user id", "no account", "no users row", "another account's row"]


@pytest.mark.parametrize("case", STALE)
async def test_a_cookie_of_an_unknown_account_is_refused_and_never_gets_another_accounts_access(
    factory: tuple[FastAPI, AsyncClient], case: str
) -> None:
    app, client = factory
    headers = cookie_headers(await _stale(app, case), "https://fact.example")
    for path in ["/api/v1/auth/session", "/api/v1/projects", "/api/v1/admin/halt"]:
        assert (await client.get(path, headers=headers)).status_code == HTTPStatus.UNAUTHORIZED, path
    assert (await client.get("/api/v1/version", headers=headers)).status_code == HTTPStatus.OK  # public: anonymous
    logout = await client.post("/api/v1/auth/logout", headers=headers)  # sign-out still clears it
    assert logout.status_code == HTTPStatus.NO_CONTENT
    assert logout.headers["set-cookie"].startswith(f'{COOKIE}=""')


async def test_signing_in_again_replaces_a_stale_cookie(factory: tuple[FastAPI, AsyncClient]) -> None:
    app, client = factory
    stale = cookie_headers(await _stale(app, "no account"))
    exchange = {**stale, "Authorization": f"Bearer {token(sub='sb-ada')}"}  # the browser still sends the old one
    response = await client.post("/api/v1/auth/session", headers=exchange)
    assert response.status_code == HTTPStatus.NO_CONTENT
    fresh = cookie_headers(client.cookies[COOKIE])
    client.cookies.clear()
    assert (await client.get("/api/v1/auth/session", headers=fresh)).json()["factory_admin"] is True


async def test_a_known_person_with_no_role_keeps_their_session(factory: tuple[FastAPI, AsyncClient]) -> None:
    app, client = factory
    headers = cookie_headers(await person(app, "sb-nobody"))
    assert (await client.get("/api/v1/auth/session", headers=headers)).status_code == HTTPStatus.OK
    assert (await client.get("/api/v1/projects", headers=headers)).json() == []


def test_supabase_without_a_session_secret_does_not_start(settings: Settings) -> None:
    hosted = prod(settings).model_copy(update={"session_secret": None})
    with pytest.raises(AuthConfigError, match="FACT_SESSION_SECRET"):
        authenticator(hosted)
