"""
Temporal JWTs for runners (`fact.api.temporal_jwt`): the JWKS Temporal verifies them with, and the exchange.

`GET /api/v1/temporal/jwks` is `public`: Temporal's frontend reads it without a credential, and it holds only public
keys. `POST /api/v1/runner/temporal-token` (`runner`, pool tokens only: the factory's own credential serves no pool)
exchanges a runner's pool tokens for a JWT valid for `temporal.jwt_lifetime`; 503 while the API has no
`temporal_jwt_key`.

The JWT reaches only the namespaces the caller's runs live in (`fact.core.temporal_namespaces`): each project whose
pool its tokens serve, and the factory's, where AI edit runs on those pools (a runner serves the factory's version on
every pool it serves, `fact.worker.version_workers`). Never another project's.

Those namespaces are registered first when missing, as a runner cannot: a project older than its namespace, and an
emptied Temporal, get theirs before a runner serves them.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Any

from fact.api.auth import PUBLIC, RUNNER
from fact.api.auth.policy import public, runner
from fact.api.auth.scope import caller_pools
from fact.api.deps import get_session
from fact.api.projects import registered
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.api.temporal_namespaces import ensure_namespace
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.pools import pool_owner
from fact.core.temporal_namespaces import namespaces
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]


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


@router.post("/runner/temporal-token", dependencies=[RUNNER, runner(pool=True)])
async def temporal_token(request: Request, session: Session) -> TemporalTokenOut:
    """Issue the runner asking a Temporal JWT: `<namespace>:worker` for each namespace its pools' runs live in."""
    signer = _signer(request)
    if signer is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, "the API has no Temporal JWT key (FACT_TEMPORAL_JWT_KEY)")
    pools = caller_pools(request)
    projects = {pool_owner(pool) for pool in pools}
    settings = request.app.state.settings
    for ref in await registered(session, onboarding=True):  # never a deleted project's, whose namespace went with it
        if ref.name in projects:
            await ensure_namespace(request.app.state.temporal, settings, ref.name)
    reached = namespaces(settings.temporal, [FACTORY_PROJECT, *projects])
    issued = signer.issue(f"pool:{','.join(sorted(pools))}", reached)
    return TemporalTokenOut(token=issued.token, expires_at=issued.expires_at)
