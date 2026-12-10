"""
Temporal JWTs for runners (`fact.api.temporal_jwt`): the JWKS Temporal verifies them with, and the exchange.

`GET /api/v1/temporal/jwks` is `public`: Temporal's frontend reads it without a credential, and it holds only public
keys. `POST /api/v1/runner/temporal-token` (`runner`) exchanges the caller's credential (a pool token, or the factory's
own) for a JWT valid for `temporal.jwt_lifetime`; 503 while the API has no `temporal_jwt_key`.

The JWT reaches only the namespaces the caller's runs live in (`fact.core.temporal_namespaces`): each project whose
pool its tokens serve, and the factory's, where AI edit runs on those pools (a runner serves the factory's version on
every pool it serves, `fact.worker.version_workers`). Never another project's. The factory's own credential (`fact dev`'s
runner, which serves every pool) gets every registered project's.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Any

from fact.api.auth import PUBLIC, RUNNER
from fact.api.auth.policy import public, runner
from fact.api.auth.scope import caller_pools
from fact.api.deps import get_session
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.models import Project
from fact.core.pools import pool_owner
from fact.core.temporal_namespaces import namespaces
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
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


@router.post("/runner/temporal-token", dependencies=[RUNNER, runner()])
async def temporal_token(request: Request, session: Session) -> TemporalTokenOut:
    """Issue the runner asking a Temporal JWT: `<namespace>:worker` for each namespace its pools' runs live in."""
    signer = _signer(request)
    if signer is None:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, "the API has no Temporal JWT key (FACT_TEMPORAL_JWT_KEY)")
    pools = caller_pools(request)
    projects = {pool_owner(pool) for pool in pools} if pools is not None else set(await registered_names(session))
    reached = namespaces(request.app.state.settings.temporal, [FACTORY_PROJECT, *projects])
    issued = signer.issue(f"pool:{','.join(sorted(pools))}" if pools is not None else "service", reached)
    return TemporalTokenOut(token=issued.token, expires_at=issued.expires_at)


async def registered_names(session: AsyncSession) -> list[str]:
    """Return every registered project's name."""
    return list(await session.scalars(select(Project.name)))
