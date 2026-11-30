"""
Hosted sign-in: a Supabase Auth JWT, verified against a test JWKS, is exchanged once for the session cookie.

The factory runs as in production (no local provider), with a session secret and a Supabase project URL; the JWKS
is served by an `httpx.MockTransport`, so no Supabase is reached.
"""

import json
import time
from collections.abc import AsyncIterator, Callable
from http import HTTPStatus
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fact.api.app import create_app
from fact.api.auth.authenticator import AuthConfigError, authenticator
from fact.api.auth.session import COOKIE
from fact.api.auth.supabase import SupabaseVerifier
from fact.core.settings import AppEnv, Settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

PROJECT = "https://project.supabase.co"
ISSUER = f"{PROJECT}/auth/v1"
KID = "test-key"
SECRET = "session-secret-for-tests"  # noqa: S105  # pragma: allowlist secret
KEY = ec.generate_private_key(ec.SECP256R1())


def _jwks() -> dict[str, Any]:
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**public, "kid": KID, "alg": "ES256", "use": "sig"}]}


def _token(key: ec.EllipticCurvePrivateKey = KEY, kid: str = KID, **claims: object) -> str:
    now = int(time.time())
    payload = {"sub": "user-1", "aud": "authenticated", "iss": ISSUER, "iat": now, "exp": now + 3600, **claims}
    return jwt.encode(payload, key, algorithm="ES256", headers={"kid": kid})


def _hs256() -> str:
    now = int(time.time())
    claims = {"sub": "user-1", "aud": "authenticated", "iss": ISSUER, "exp": now + 3600}
    return jwt.encode(claims, SECRET * 2, algorithm="HS256", headers={"kid": KID})


def _prod(settings: Settings) -> Settings:
    update = {"env": AppEnv.PRODUCTION, "session_secret": SECRET, "supabase": {"url": PROJECT}}
    return Settings.model_validate({**settings.model_dump(exclude_unset=True), **update})


@pytest.fixture
async def hosted(settings: Settings) -> AsyncIterator[tuple[AsyncClient, list[str]]]:
    """Run a production API whose verifier reads the test JWKS; yield its client and the JWKS URLs fetched."""
    fetched: list[str] = []

    def serve(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        return httpx.Response(HTTPStatus.OK, json=_jwks())

    app: FastAPI = create_app(_prod(settings))
    async with app.router.lifespan_context(app):
        app.state.auth.supabase = SupabaseVerifier(PROJECT, "authenticated", transport=httpx.MockTransport(serve))
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="https://fact.example") as client:
            yield client, fetched


async def test_a_valid_jwt_gets_the_session_cookie_that_signs_later_calls_in_as_its_user(
    hosted: tuple[AsyncClient, list[str]],
) -> None:
    client, fetched = hosted
    assert (await client.get("/api/v1/auth/session")).status_code == HTTPStatus.UNAUTHORIZED
    github = {
        "email": "ada@example.com",
        "user_metadata": {"full_name": "Ada Lovelace", "avatar_url": "https://avatars.example/ada.png"},
        "app_metadata": {"provider": "github"},
    }
    response = await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {_token(**github)}"})
    assert response.status_code == HTTPStatus.NO_CONTENT
    cookie = response.headers["set-cookie"].lower()
    assert all(attribute in cookie for attribute in ["httponly", "secure", "samesite=strict"])
    assert fetched == [f"{ISSUER}/.well-known/jwks.json"]
    assert (await client.get("/api/v1/projects")).status_code == HTTPStatus.OK
    assert (await client.get("/api/v1/auth/session")).json() == {
        "auth_class": "user",
        "name": "Ada Lovelace",
        "email": "ada@example.com",
        "avatar_url": "https://avatars.example/ada.png",
        "provider": "github",
    }  # who signed in, carried in the signed cookie
    await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {_token()}"})
    assert len(fetched) == 1  # the key set is kept


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(lambda: _token(iat=int(time.time()) + 10, nbf=int(time.time()) + 10), id="issued just ahead"),
        pytest.param(lambda: _token(exp=int(time.time()) - 10), id="expired just now"),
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
        pytest.param(lambda: _token(exp=int(time.time()) - 120), id="expired"),
        pytest.param(lambda: _token(iss="https://other.supabase.co/auth/v1"), id="another issuer"),
        pytest.param(lambda: _token(aud="anon"), id="another audience"),
        pytest.param(lambda: _token(key=ec.generate_private_key(ec.SECP256R1())), id="another key"),
        pytest.param(lambda: _token(kid="unknown"), id="unknown key id"),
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
    await client.post("/api/v1/auth/session", headers={"Authorization": f"Bearer {_token()}"})
    response = await client.post("/api/v1/auth/logout", headers={"Origin": "https://fact.example"})
    assert response.status_code == HTTPStatus.NO_CONTENT
    assert response.headers["set-cookie"].startswith(f'{COOKIE}=""')
    assert COOKIE not in client.cookies
    assert (await client.get("/api/v1/auth/session")).status_code == HTTPStatus.UNAUTHORIZED


def test_supabase_without_a_session_secret_does_not_start(settings: Settings) -> None:
    prod = _prod(settings).model_copy(update={"session_secret": None})
    with pytest.raises(AuthConfigError, match="FACT_SESSION_SECRET"):
        authenticator(prod)
