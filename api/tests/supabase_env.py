"""Hosted sign-in for the API tests: a test Supabase project's JWKS and JWTs, and a production API that verifies them."""

import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from fact.api.app import create_app
from fact.api.auth.supabase import SupabaseVerifier
from fact.core.settings import AppEnv, Settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from project_homes import register_homes

PROJECT = "https://project.supabase.co"
ISSUER = f"{PROJECT}/auth/v1"
KID = "test-key"
SECRET = "session-secret-for-tests"  # noqa: S105
KEY = ec.generate_private_key(ec.SECP256R1())
ORIGIN = "https://fact.example"


def jwks() -> dict[str, Any]:
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**public, "kid": KID, "alg": "ES256", "use": "sig"}]}


def token(key: ec.EllipticCurvePrivateKey = KEY, kid: str = KID, **claims: object) -> str:
    """Sign a JWT of the test project; a factory admin's unless `app_metadata` says otherwise."""
    now = int(time.time())
    payload = {"sub": "user-1", "aud": "authenticated", "iss": ISSUER, "iat": now, "exp": now + 3600}
    payload |= {"app_metadata": {"factory_admin": True}, **claims}
    return jwt.encode(payload, key, algorithm="ES256", headers={"kid": kid})


def prod(settings: Settings, **update: object) -> Settings:
    """Return `settings` as the hosted factory's: production, a session secret and the test Supabase project."""
    update = {"env": AppEnv.PRODUCTION, "session_secret": SECRET, "supabase": {"url": PROJECT}, **update}
    return Settings.model_validate({**settings.model_dump(exclude_unset=True), **update})


def github_account(github_id: int, login: str) -> dict[str, Any]:
    """Return a Supabase account (`/auth/v1/user`) whose GitHub identity is `login`, as Supabase stores it."""
    data = {"sub": str(github_id), "provider_id": str(github_id), "user_name": login}
    identity = {"id": "identity-uuid", "provider": "github", "provider_id": str(github_id), "identity_data": data}
    return {"identities": [identity]}


@asynccontextmanager
async def hosted_api(
    settings: Settings, fetched: list[str] | None = None, accounts: dict[str, dict[str, Any]] | None = None
) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    """
    Run a production API with the test Supabase project; yield it and a client.

    Its verifier reads the test JWKS (recording each fetch in `fetched`) and serves `/auth/v1/user` from `accounts`, by
    the Bearer token's `sub` (an account with no identities when it is not there).
    """

    def serve(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/v1/user":
            bearer = request.headers["authorization"].removeprefix("Bearer ")
            sub = jwt.decode(bearer, options={"verify_signature": False})["sub"]
            return httpx.Response(HTTPStatus.OK, json=(accounts or {}).get(sub, {"identities": []}))
        if fetched is not None:
            fetched.append(str(request.url))
        return httpx.Response(HTTPStatus.OK, json=jwks())

    app: FastAPI = create_app(settings)
    async with app.router.lifespan_context(app):
        await register_homes(settings, app.state.sessions)
        app.state.auth.supabase = SupabaseVerifier(PROJECT, "authenticated", transport=httpx.MockTransport(serve))
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url=ORIGIN) as client:
            yield app, client
