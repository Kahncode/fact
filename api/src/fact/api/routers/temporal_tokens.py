"""
Temporal JWTs for runners (`fact.api.temporal_jwt`): the JWKS Temporal verifies them with, and the exchange.

`GET /api/v1/temporal/jwks` is `public`: Temporal's frontend reads it without a credential, and it holds only public
keys. `POST /api/v1/runner/temporal-token` (`runner`) exchanges the caller's credential (a pool token, or the factory's
own) for a JWT valid for `temporal.jwt_lifetime`; 503 while the API has no `temporal_jwt_key`.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Any

from fact.api.auth import PUBLIC, RUNNER
from fact.api.auth.policy import public, runner
from fact.api.auth.scope import caller_pools
from fact.api.temporal_jwt import TemporalJwtSigner
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1")


class TemporalTokenOut(BaseModel):
    token: str
    expires_at: datetime


def _signer(request: Request) -> TemporalJwtSigner | None:
    return getattr(request.app.state, "temporal_jwt", None)


@router.get("/temporal/jwks", dependencies=[PUBLIC, public()])
async def temporal_jwks(request: Request) -> dict[str, Any]:
    """Return the public keys Temporal JWTs are signed with (none while the API has no key)."""
    signer = _signer(request)
    return signer.jwks() if signer is not None else {"keys": []}


@router.post("/runner/temporal-token", dependencies=[RUNNER, runner()])
async def temporal_token(request: Request) -> TemporalTokenOut:
    """Issue a `<namespace>:worker` Temporal JWT to the runner asking."""
    signer = _signer(request)
    if signer is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, "the API has no Temporal JWT key (FACT_TEMPORAL_JWT_KEY)")
    pools = caller_pools(request)
    issued = signer.issue(f"pool:{','.join(sorted(pools))}" if pools is not None else "service")
    return TemporalTokenOut(token=issued.token, expires_at=issued.expires_at)
