"""Temporal JWTs: a pool token gets a short-lived `<namespace>:worker` JWT that the published JWKS verifies."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fact.api.auth import pool_tokens
from fact.api.temporal_jwt import JwtKeyError, TemporalJwtSigner
from fastapi import FastAPI
from httpx import AsyncClient

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _pem(key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


@pytest.fixture(scope="module")
def pem() -> str:
    return _pem(rsa.generate_private_key(public_exponent=65537, key_size=2048))


async def test_a_pool_token_gets_a_worker_jwt_the_jwks_verifies(app: FastAPI, client: AsyncClient, pem: str) -> None:
    app.state.temporal_jwt = TemporalJwtSigner(pem, "default", timedelta(minutes=10), clock=lambda: T0)
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, "fact/docker", "pc")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"}

    issued = await client.post("/api/v1/runner/temporal-token", headers=runner)
    jwks = await client.get("/api/v1/temporal/jwks", headers={})  # public: Temporal reads it without a credential

    assert issued.status_code == HTTPStatus.OK
    assert datetime.fromisoformat(issued.json()["expires_at"]) == T0 + timedelta(minutes=10)
    (key,) = jwks.json()["keys"]
    claims = jwt.decode(issued.json()["token"], jwt.PyJWK(key).key, algorithms=["RS256"], options={"verify_exp": False})
    assert claims == {
        "sub": "pool:fact/docker",
        "permissions": ["default:worker"],
        "iat": int(T0.timestamp()),
        "exp": int((T0 + timedelta(minutes=10)).timestamp()),
    }


async def test_without_a_key_no_jwt_is_issued(app: FastAPI, client: AsyncClient) -> None:
    assert app.state.temporal_jwt is None  # the test settings have no `temporal_jwt_key`
    assert (await client.post("/api/v1/runner/temporal-token")).status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert (await client.get("/api/v1/temporal/jwks")).json() == {"keys": []}


def test_a_key_that_is_not_rsa_is_refused() -> None:
    with pytest.raises(JwtKeyError, match="RSA"):
        TemporalJwtSigner(_pem(ec.generate_private_key(ec.SECP256R1())), "default", timedelta(minutes=10))
