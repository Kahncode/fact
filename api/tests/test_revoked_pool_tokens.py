"""
A revoked pool token refuses its own pool, not the runner's call, and the answer names the pool.

Deleting a project revokes every token of its pools: the runner still holding one is told so, and the token never
reaches a project created again under that name.
"""

from datetime import UTC, datetime
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.core.auth_models import PoolToken
from fact.core.models import Project
from fact.core.runner_auth import REVOKED_POOLS_HEADER
from fact.core.runner_models import RunnerHeartbeat
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select

MACHINE = "machine-1"
PROJECTS = "/api/v1/runner/projects"
GONE, KEPT = "remote/docker", "fact/docker"  # a pool of each project the test fact.yaml lists


def _as_runner(*tokens: str, machine: str = MACHINE) -> dict[str, str]:
    others = {"X-Fact-Pool-Tokens": ",".join(tokens[1:])} if tokens[1:] else {}
    return {"Authorization": f"Bearer {tokens[0]}", "X-Fact-Machine-Id": machine, **others}


async def _token(app: FastAPI, pool: str, *, revoked: bool = False) -> str:
    async with app.state.sessions() as session:
        created = await pool_tokens.create(session, pool, "test")
        if revoked:
            await pool_tokens.revoke(session, pool, created.row.id)
        return created.token


async def _project(app: FastAPI, name: str) -> None:
    async with app.state.sessions() as session:
        session.add(Project(name=name, home_repo=f"acme/{name}"))
        await session.commit()


async def _valid(app: FastAPI) -> set[str]:
    """Return the pools of the tokens not revoked."""
    async with app.state.sessions() as session:
        return {row.pool for row in await pool_tokens.active(session)}


async def _beating(app: FastAPI) -> set[str]:
    async with app.state.sessions() as session:
        return set(await session.scalars(select(RunnerHeartbeat.pool)))


def _beat(*pools: str) -> dict[str, object]:
    return {"machine_id": MACHINE, "pools": [{"pool": p, "slots": 1, "free": 1} for p in pools]}


def _named(response: Response) -> str | None:
    return response.headers.get(REVOKED_POOLS_HEADER)


@pytest.mark.parametrize("bearer", ["revoked", "valid"])
async def test_a_revoked_token_beside_a_valid_one_refuses_its_own_pool_alone(
    app: FastAPI, client: AsyncClient, bearer: str
) -> None:
    revoked, valid = await _token(app, GONE, revoked=True), await _token(app, KEPT)
    headers = _as_runner(*((revoked, valid) if bearer == "revoked" else (valid, revoked)))

    listed = await client.get(PROJECTS, headers=headers)
    beat = await client.put("/api/v1/runner/heartbeat", json=_beat(GONE, KEPT), headers=headers)

    assert ([p["name"] for p in listed.json()], _named(listed)) == (["fact"], GONE)
    assert (beat.status_code, _named(beat)) == (HTTPStatus.OK, GONE)
    assert await _beating(app) == {KEPT}
    assert _named(await client.get(PROJECTS, headers=_as_runner(valid))) is None


async def test_a_call_with_only_revoked_tokens_is_refused_naming_their_pools(app: FastAPI, client: AsyncClient) -> None:
    tokens = [await _token(app, pool, revoked=True) for pool in (GONE, KEPT)]

    refused = await client.get(PROJECTS, headers=_as_runner(*tokens))

    assert (refused.status_code, _named(refused)) == (HTTPStatus.UNAUTHORIZED, f"{KEPT},{GONE}")
    assert GONE in refused.json()["detail"]


async def test_an_unknown_token_or_another_machines_refuses_the_call_and_names_no_pool(
    app: FastAPI, client: AsyncClient
) -> None:
    revoked, valid = await _token(app, GONE, revoked=True), await _token(app, KEPT)
    unknown = await client.get(PROJECTS, headers=_as_runner(revoked, valid, "fact_pool_unknown"))
    assert (unknown.status_code, _named(unknown)) == (HTTPStatus.UNAUTHORIZED, None)

    bound = await _token(app, GONE)
    beat = await client.put("/api/v1/runner/heartbeat", json=_beat(GONE), headers=_as_runner(bound))
    assert beat.status_code == HTTPStatus.OK
    async with app.state.sessions() as session:
        row = await session.scalar(select(PoolToken).where(PoolToken.token_hash == pool_tokens.token_hash(bound)))
        await pool_tokens.revoke(session, GONE, row.id)
    elsewhere = await client.get(PROJECTS, headers=_as_runner(valid, bound, machine="machine-2"))
    assert (elsewhere.status_code, _named(elsewhere)) == (HTTPStatus.FORBIDDEN, None)


async def test_a_runner_giving_up_a_token_revoked_already_revokes_no_other_of_the_call(
    app: FastAPI, client: AsyncClient
) -> None:
    revoked, valid = await _token(app, GONE, revoked=True), await _token(app, KEPT)

    answer = await client.delete("/api/v1/runner/token", headers=_as_runner(revoked, valid))

    assert answer.status_code == HTTPStatus.NOT_FOUND
    assert await _valid(app) == {KEPT}


async def test_a_deleted_projects_tokens_are_refused_at_once_even_once_it_is_created_again(
    app: FastAPI, client: AsyncClient
) -> None:
    await _project(app, "re_mote")
    pool, lookalike = "re_mote/docker", "reXmote/docker"  # `_` is any character to a LIKE
    token, spare = await _token(app, pool), await _token(app, "re_mote/local")
    kept = [await _token(app, p) for p in (lookalike, KEPT)]
    async with app.state.sessions() as session:
        for name in (pool, lookalike, KEPT):
            session.add(RunnerHeartbeat(pool=name, machine_id=MACHINE, slots=1, free=1, last_seen=datetime.now(UTC)))
        await session.commit()
    assert (await client.get(PROJECTS, headers=_as_runner(token))).status_code == HTTPStatus.OK  # kept in memory now

    deleted = await client.request("DELETE", "/api/v1/projects/re_mote", json={"name": "re_mote"})
    assert deleted.status_code == HTTPStatus.NO_CONTENT, deleted.text

    assert await _valid(app) == {lookalike, KEPT}
    assert await _beating(app) == {lookalike, KEPT}
    await _project(app, "re_mote")
    for old in (token, spare):
        refused = await client.get(PROJECTS, headers=_as_runner(old))
        assert refused.status_code == HTTPStatus.UNAUTHORIZED
    assert (await client.get(PROJECTS, headers=_as_runner(*kept))).status_code == HTTPStatus.OK
