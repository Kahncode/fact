"""
The runner pools and their pool tokens (`user` routes). A pool is keyed `<project>/<pool>` (`fact.core.pools`).

- `GET /api/v1/pools` (a factory admin): every pool, the factory's own and each project's, with its tokens not revoked
  (and any other pool that still has some, `pool_type` null), never a token itself, its connected runners
  (`fact.api.capacity`) with why they take no new run, if they do not (`hold`), and the pause that holds it now, with
  who set it and until when, or none for a person's (`pause`). What Settings' Runners section and `/admin/pools` show
  is in it too: its cap and the slots its runs hold, its runners (`connections`: one per token a heartbeat bound to
  its machine, connected or not, with the token's name, how it runs the pool (`type`, `docker` or `local`), its slots
  and free ones, last seen, fact version, hold, the secret names it lacks, never a value, and the runs it holds with
  their task titles; plus a runner connected with the
  factory's own credential, with no token) and its tokens no runner used yet (`waiting`, "Waiting to connect").
- `GET /api/v1/pools/{project}` (an admin of the project; a factory admin for `_factory`): the same for the project's
  own pools.
- `POST /api/v1/pools/{project}/{pool}/tokens`: create one (201) for a pool the project declares (the factory's pool:
  `_factory`), or, for an onboarding project, before any of its config is merged, the pool onboarding connects
  (`fact.api.onboarding_connect.connect_pool`: its home's `runner_pool`, else the scaffold's `default`); the response
  is the only time the token is shown. A project's admin (who answers its onboarding's gates), a factory admin for the
  factory's.
- `PATCH /api/v1/pools/{project}/{pool}/tokens/{id}`: rename it, which is its runner's name; the token keeps working.
- `DELETE /api/v1/pools/{project}/{pool}/tokens/{id}`: revoke it (204): every runner using it is refused from then on.
"""

from datetime import UTC, datetime
from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import pool_tokens as tokens
from fact.api.auth.policy import factory_admin, project
from fact.api.auth.resolvers import by_project
from fact.api.capacity import connected, seen
from fact.api.deps import get_session
from fact.api.onboarding_connect import connect_pool
from fact.api.pool_pauses import effective_pauses
from fact.api.pools import all_pools, catalog, loads, members
from fact.api.project_home import HomeError
from fact.api.projects import is_onboarding
from fact.api.run_counts import active_by_project, held_by_project
from fact.core.auth_models import PoolToken
from fact.core.capacity import RunnerSeen
from fact.core.models import Project, Run
from fact.core.pool_pause import PoolPause
from fact.core.pools import RunnerPoolSettings, find_pool, pool_key, pool_owner
from fact.core.runner_settings import RunType
from fact.core.scheduler import PoolLoad
from fact.core.task_mirror_models import MirroredTask
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
ADMIN = project("admin", by_project())
TOKEN_NAME_MAX_CHARS = 200  # a runner's name, its token's


class PoolTokenOut(BaseModel):
    id: int
    pool: str  # `<project>/<pool>`
    name: str
    created_at: datetime
    last_used_at: datetime | None
    machine_id: str | None = None  # the machine its first heartbeat bound it to; None: waiting to connect


class HeldRun(BaseModel):
    """A run holding one of a runner's slots, as its heartbeat said."""

    id: str
    task_key: str | None = None  # None: a run the factory does not know (yet)
    title: str | None = None  # its task's title, from the task mirror


class RunnerOut(BaseModel):
    """A runner of the pool: one token and the machine it is bound to, as its last heartbeat said."""

    token_id: int | None  # None: a runner connected with the factory's own credential, which has no token
    name: str | None  # the token's name
    machine_id: str
    connected: bool  # seen within the last two minutes; else it shows Disconnected
    type: RunType | None = None  # how it runs the pool, as its heartbeat said: `docker` or `local`
    slots: int = 0  # the machine's
    free: int = 0
    shared: bool = False  # other projects' pools use its slots too, never which
    last_seen: datetime | None = None  # None: bound, yet no heartbeat of this pool is kept
    version: str | None = None  # its fact version
    hold: str | None = None  # why it takes no new run (Docker not running)
    missing_secrets: list[str] = Field(default_factory=list)  # names only, never a value
    runs: list[HeldRun] = Field(default_factory=list)


class RunnerPoolOut(BaseModel):
    name: str  # `<project>/<pool>`
    pool_type: str | None  # null: a pool no one declares any more, which still has tokens
    tokens: list[PoolTokenOut]
    runners: list[RunnerSeen] = Field(default_factory=list)  # connected: seen within the last two minutes
    hold: str = ""  # why its runners take no new run: none connected, none free
    pause: PoolPause | None = None  # its pause, while it holds (`fact.core.pool_pause`)
    max_concurrent_runs: int | None = None  # its cap; null for a pool no one declares
    slots_held: int = 0  # the runs of its project holding one of its slots
    connections: list[RunnerOut] = Field(default_factory=list)  # one per runner: a token bound to its machine
    waiting: list[PoolTokenOut] = Field(default_factory=list)  # tokens no runner used yet: "Waiting to connect"


class PoolTokenCreate(BaseModel):
    name: str = Field(min_length=1, max_length=TOKEN_NAME_MAX_CHARS)


class PoolTokenRename(BaseModel):
    name: str = Field(min_length=1, max_length=TOKEN_NAME_MAX_CHARS)


class PoolTokenCreated(BaseModel):
    """The new token's record, and the token itself: shown this once, never again."""

    record: PoolTokenOut
    token: str


def _out(row: PoolToken) -> PoolTokenOut:
    created = tokens.aware(row.created_at)
    assert created is not None  # noqa: S101 (a NOT NULL column)
    return PoolTokenOut(
        id=row.id,
        pool=row.pool,
        name=row.name,
        created_at=created,
        last_used_at=tokens.aware(row.last_used_at),
        machine_id=row.machine_id,
    )


async def _held_runs(session: AsyncSession, ids: set[str]) -> dict[str, HeldRun]:
    """Return each run of `ids` the factory knows, with its task's key and title (the mirror's)."""
    if not ids:
        return {}
    query = (
        select(Run.id, Run.task_key, MirroredTask.title)
        .outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
        .where(Run.id.in_(ids))
    )
    return {
        run_id: HeldRun(id=run_id, task_key=key, title=title or None)
        for run_id, key, title in (await session.execute(query)).all()
    }


def _connections(
    pool: str, rows: list[PoolToken], runners: list[RunnerSeen], runs: dict[str, HeldRun], now: datetime
) -> list[RunnerOut]:
    """One per token of `pool` bound to a machine, then one per connected runner no token of the pool is bound to."""

    def out(token: PoolToken | None, runner: RunnerSeen | None, machine_id: str) -> RunnerOut:
        found = RunnerOut(
            token_id=token.id if token else None,
            name=token.name if token else None,
            machine_id=machine_id,
            connected=runner is not None and runner.connected(now),
        )
        if runner is None:
            return found
        held = [runs.get(r, HeldRun(id=r)) for r in runner.runs]
        return found.model_copy(update=runner.model_dump(exclude={"machine_id", "runs", "stopped"}) | {"runs": held})

    by_machine = {r.machine_id: r for r in runners}
    bound = [r for r in rows if r.pool == pool and r.machine_id is not None]
    listed = [out(t, by_machine.get(t.machine_id or ""), t.machine_id or "") for t in bound]
    machines = {t.machine_id for t in bound}
    return listed + [out(None, r, r.machine_id) for r in runners if r.machine_id not in machines and r.connected(now)]


async def _listed(request: Request, session: AsyncSession, owner: str | None) -> list[RunnerPoolOut]:
    """Every pool of `owner` (of everyone: None) with its load, tokens, runners and pause."""
    settings, now = request.app.state.settings, datetime.now(UTC)
    found = await members(settings, session)
    pools = catalog(settings, found)
    rows = [r for r in await tokens.active(session) if owner is None or pool_owner(r.pool) == owner]
    runners, everyone = await connected(session, now), await seen(session)
    active, held = await active_by_project(session), await held_by_project(session)
    pauses = await effective_pauses(pools, session)
    load: dict[str, PoolLoad | None] = {
        p.pool: p
        for p in loads(settings, found, active, held, runners, pauses=pauses)[0]
        if owner is None or pool_owner(p.pool) == owner
    }
    for row in rows:
        load.setdefault(row.pool, None)  # a pool no one declares any more, which still has tokens
    runs = await _held_runs(session, {r for name in load for s in everyone.get(name, []) for r in s.runs})
    return [
        RunnerPoolOut(
            name=name,
            pool_type=pool.pool_type if pool else None,
            tokens=[_out(r) for r in rows if r.pool == name],
            runners=runners.get(name, []),
            hold=pool.hold if pool else "",
            pause=pauses.get(name),
            max_concurrent_runs=pool.max_concurrent_runs if pool else None,
            slots_held=pool.slots if pool else 0,
            connections=_connections(name, rows, everyone.get(name, []), runs, now),
            waiting=[_out(r) for r in rows if r.pool == name and r.machine_id is None],
        )
        for name, pool in load.items()
    ]


async def declared(request: Request, session: AsyncSession, key: str) -> RunnerPoolSettings:
    """Return the pool of `key`; 404 when its project (the factory, for `_factory`) declares none by that name."""
    found = find_pool(await all_pools(request.app.state.settings, session), key)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown runner pool: {key}")
    return found


async def token_pool(request: Request, session: AsyncSession, project: str, pool: str) -> str:
    """
    Return the key of the pool a token is made for; 404 for a pool the project does not declare.

    An onboarding project declares none yet: its pool is the one onboarding connects (`connect_pool`), 502 when its
    home cannot be read.
    """
    row = await session.scalar(select(Project).where(Project.name == project))
    if row is None or not is_onboarding(row):
        return (await declared(request, session, pool_key(project, pool))).name
    try:
        name = await connect_pool(request.app.state.settings, row)
    except HomeError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if pool != name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project} onboards with pool {name}, not {pool}")
    return pool_key(project, name)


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
    key = await token_pool(request, session, project, pool)
    created = await tokens.create(session, key, body.name.strip() or body.name)
    await audit.record(session, request, "pool.token_create", key, detail={"token_id": created.row.id})
    await session.commit()
    return PoolTokenCreated(record=_out(created.row), token=created.token)


@router.patch("/pools/{project}/{pool}/tokens/{token_id}", dependencies=[ADMIN])
async def rename_pool_token(  # noqa: PLR0913, PLR0917 - the path, the body and the request
    project: str, pool: str, token_id: int, body: PoolTokenRename, request: Request, session: Session
) -> PoolTokenOut:
    key = pool_key(project, pool)
    row = await tokens.rename(session, key, token_id, body.name.strip() or body.name)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Pool {key} has no token {token_id}")
    await audit.record(session, request, "pool.token_rename", key, detail={"token_id": token_id})
    await session.commit()
    return _out(row)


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
