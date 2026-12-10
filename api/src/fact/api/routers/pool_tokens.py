"""
The runner pools and their pool tokens (`user` routes). A pool is keyed `<project>/<pool>` (`fact.core.pools`).

- `GET /api/v1/pools` (a factory admin): every pool, the factory's own and each project's, with its tokens not revoked
  (and any other pool that still has some, `pool_type` null), never a token itself, its connected runners
  (`fact.api.capacity`) with why they take no new run, if they do not (`hold`), and the pause that holds it now, with
  who set it and until when (`pause`).
- `GET /api/v1/pools/{project}` (an admin of the project): the same for the project's own pools.
- `POST /api/v1/pools/{project}/{pool}/tokens`: create one (201) for a pool the project declares (the factory's pool:
  `_factory`); the response is the only time the token is shown. A project's admin, a factory admin for the factory's.
- `DELETE /api/v1/pools/{project}/{pool}/tokens/{id}`: revoke it (204): every runner using it is refused from then on.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import pool_tokens as tokens
from fact.api.auth.policy import factory_admin, project
from fact.api.auth.resolvers import by_project
from fact.api.capacity import connected
from fact.api.deps import get_session
from fact.api.pool_pauses import effective_pauses
from fact.api.pools import all_pools
from fact.core.auth_models import PoolToken
from fact.core.capacity import RunnerSeen, capacity_hold
from fact.core.pool_pause import PoolPause
from fact.core.pools import RunnerPoolSettings, find_pool, pool_key, pool_owner
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
ADMIN = project("admin", by_project())


class PoolTokenOut(BaseModel):
    id: int
    pool: str  # `<project>/<pool>`
    name: str
    created_at: datetime
    last_used_at: datetime | None


class RunnerPoolOut(BaseModel):
    name: str  # `<project>/<pool>`
    pool_type: str | None  # null: a pool no one declares any more, which still has tokens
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


async def _listed(request: Request, session: AsyncSession, owner: str | None) -> list[RunnerPoolOut]:
    """Every pool of `owner` (of everyone: None) with its tokens, runners and pause."""
    pools = await all_pools(request.app.state.settings, session)
    rows = [r for r in await tokens.active(session) if owner is None or pool_owner(r.pool) == owner]
    pool_types: dict[str, str | None] = {p.name: p.type for p in pools if owner is None or pool_owner(p.name) == owner}
    for row in rows:
        pool_types.setdefault(row.pool, None)
    runners = await connected(session, datetime.now(UTC))
    pauses = await effective_pauses(pools, session)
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


async def declared(request: Request, session: AsyncSession, key: str) -> RunnerPoolSettings:
    """Return the pool of `key`; 404 when its project (the factory, for `_factory`) declares none by that name."""
    found = find_pool(await all_pools(request.app.state.settings, session), key)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown runner pool: {key}")
    return found


@router.get("/pools", dependencies=[factory_admin()])
async def list_pools(request: Request, session: Session) -> list[RunnerPoolOut]:
    return await _listed(request, session, None)


@router.get("/pools/{project}", dependencies=[ADMIN])
async def list_project_pools(project: str, request: Request, session: Session) -> list[RunnerPoolOut]:
    return await _listed(request, session, project)


@router.post("/pools/{project}/{pool}/tokens", status_code=status.HTTP_201_CREATED, dependencies=[ADMIN])
async def create_pool_token(
    project: str, pool: str, body: PoolTokenCreate, request: Request, session: Session
) -> PoolTokenCreated:
    key = (await declared(request, session, pool_key(project, pool))).name
    created = await tokens.create(session, key, body.name.strip() or body.name)
    await audit.record(session, request, "pool.token_create", key, detail={"token_id": created.row.id})
    await session.commit()
    return PoolTokenCreated(record=_out(created.row), token=created.token)


@router.delete(
    "/pools/{project}/{pool}/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[ADMIN]
)
async def revoke_pool_token(project: str, pool: str, token_id: int, request: Request, session: Session) -> Response:
    key = pool_key(project, pool)
    if not await tokens.revoke(session, key, token_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Pool {key} has no token {token_id}")
    await audit.record(session, request, "pool.token_revoke", key, detail={"token_id": token_id})
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
