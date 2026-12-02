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

PROJECT = "https://project.supabase.co"
ISSUER = f"{PROJECT}/auth/v1"
KID = "test-key"
SECRET = "session-secret-for-tests"  # noqa: S105  # pragma: allowlist secret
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


@asynccontextmanager
async def hosted_api(
    settings: Settings, fetched: list[str] | None = None
) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    """Run a production API whose verifier reads the test JWKS (recording each URL in `fetched`); yield it and a client."""

    def serve(request: httpx.Request) -> httpx.Response:
        if fetched is not None:
            fetched.append(str(request.url))
        return httpx.Response(HTTPStatus.OK, json=jwks())

    app: FastAPI = create_app(settings)
    async with app.router.lifespan_context(app):
        app.state.auth.supabase = SupabaseVerifier(PROJECT, "authenticated", transport=httpx.MockTransport(serve))
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url=ORIGIN) as client:
            yield app, client
