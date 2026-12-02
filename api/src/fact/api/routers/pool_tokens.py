"""
The runner pools and their pool tokens, for the factory's Settings page (`user` routes).

- `GET /api/v1/pools`: each pool of the factory settings with its tokens not revoked (and any other pool that still
  has some, `pool_type` null), never a token itself, its connected runners (`fact.api.capacity`) with why they take no
  new run, if they do not (`hold`), and the pause that holds it now, with who set it and until when (`pause`).
- `POST /api/v1/pools/{pool}/tokens`: create one (201); the response is the only time the token is shown.
- `DELETE /api/v1/pools/{pool}/tokens/{id}`: revoke it (204): every runner using it is refused from then on.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import pool_tokens as tokens
from fact.api.auth.policy import factory_admin
from fact.api.capacity import connected
from fact.api.deps import get_session
from fact.api.pool_pauses import effective_pauses
from fact.core.auth_models import PoolToken
from fact.core.capacity import RunnerSeen, capacity_hold
from fact.core.pool_pause import PoolPause
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, factory_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]


class PoolTokenOut(BaseModel):
    id: int
    pool: str
    name: str
    created_at: datetime
    last_used_at: datetime | None


class RunnerPoolOut(BaseModel):
    name: str
    pool_type: str | None  # null: a pool the factory settings no longer define, which still has tokens
    tokens: list[PoolTokenOut]
    runners: list[RunnerSeen] = Field(default_factory=list)  # connected: seen within the last two minutes
    hold: str = ""  # why its runners take no new run: none connected, none free
    pause: PoolPause | None = None  # its own pause or a blocking pool's, while it holds (`fact.core.pool_pause`)


class PoolTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class PoolTokenCreated(BaseModel):
    """The new token's record, and the token itself: shown this once, never again."""

    record: PoolTokenOut
    token: str


def _out(row: PoolToken) -> PoolTokenOut:
    created = tokens.aware(row.created_at)
    assert created is not None  # noqa: S101 (a NOT NULL column)
    return PoolTokenOut(
        id=row.id, pool=row.pool, name=row.name, created_at=created, last_used_at=tokens.aware(row.last_used_at)
    )


def _defined(request: Request, pool: str) -> None:
    if pool not in {p.name for p in request.app.state.settings.pools}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown runner pool: {pool}")


@router.get("/pools")
async def list_pools(request: Request, session: Session) -> list[RunnerPoolOut]:
    rows = await tokens.active(session)
    pool_types: dict[str, str | None] = {p.name: p.type for p in request.app.state.settings.pools}
    for row in rows:
        pool_types.setdefault(row.pool, None)
    runners = await connected(session, datetime.now(UTC))
    pauses = await effective_pauses(request.app.state.settings, session)
    return [
        RunnerPoolOut(
            name=name,
            pool_type=pool_type,
            tokens=[_out(r) for r in rows if r.pool == name],
            runners=runners.get(name, []),
            hold=capacity_hold(name, runners.get(name, [])),
            pause=pauses.get(name),
        )
        for name, pool_type in pool_types.items()
    ]


@router.post("/pools/{pool}/tokens", status_code=status.HTTP_201_CREATED)
async def create_pool_token(pool: str, body: PoolTokenCreate, request: Request, session: Session) -> PoolTokenCreated:
    _defined(request, pool)
    created = await tokens.create(session, pool, body.name.strip() or body.name)
    await audit.record(session, request, "pool.token_create", pool, detail={"token_id": created.row.id})
    await session.commit()
    return PoolTokenCreated(record=_out(created.row), token=created.token)


@router.delete("/pools/{pool}/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_pool_token(pool: str, token_id: int, request: Request, session: Session) -> Response:
    if not await tokens.revoke(session, pool, token_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Pool {pool} has no token {token_id}")
    await audit.record(session, request, "pool.token_revoke", pool, detail={"token_id": token_id})
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
