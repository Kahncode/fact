"""
Pool tokens: shown once and stored hashed, refused once revoked, and reaching only their own pool's runs.

Project `fact` of the test settings names pool `docker` in its `.fact/project.yaml`; `local` is the settings' pool.
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

from fact.api.auth import pool_tokens
from fact.core.auth_models import PoolToken
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

MACHINE = {"X-Fact-Machine-Id": "machine-1"}
T0 = datetime(2026, 1, 1, tzinfo=UTC)
STEP = {"stage_id": "implement", "kind": "agent", "attempt": 1, "queued_at": T0.isoformat()}


def _as_runner(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", **MACHINE}


async def _run(client: AsyncClient) -> str:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _token(app: FastAPI, pool: str) -> str:
    async with app.state.sessions() as session:
        return (await pool_tokens.create(session, pool, "test")).token


async def _rows(app: FastAPI) -> list[PoolToken]:
    async with app.state.sessions() as session:
        return list(await session.scalars(select(PoolToken)))


def _local_tokens(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return next(p for p in listed if p["name"] == "local")["tokens"]


async def test_a_token_is_shown_once_and_only_its_hash_is_stored(app: FastAPI, client: AsyncClient) -> None:
    created = await client.post("/api/v1/pools/local/tokens", json={"name": "my pc"})
    assert created.status_code == HTTPStatus.CREATED
    token = created.json()["token"]
    (row,) = await _rows(app)
    assert row.token_hash == pool_tokens.token_hash(token)
    assert token not in {row.name, row.pool, row.token_hash}
    listed = await client.get("/api/v1/pools")
    assert token not in listed.text
    assert _local_tokens(listed.json()) == [created.json()["record"]]
    assert (await client.post("/api/v1/pools/nowhere/tokens", json={"name": "x"})).status_code == HTTPStatus.NOT_FOUND


async def test_a_used_token_records_when_and_a_revoked_one_is_refused(app: FastAPI, client: AsyncClient) -> None:
    run_id = await _run(client)
    token = await _token(app, "docker")
    (row,) = await _rows(app)
    assert row.last_used_at is None
    used = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=_as_runner(token))
    assert used.status_code == HTTPStatus.CREATED, used.text
    (row,) = await _rows(app)
    assert row.last_used_at is not None
    no_machine = {"Authorization": f"Bearer {token}"}
    assert (
        await client.put("/api/v1/usage/claude", json={"windows": []}, headers=no_machine)
    ).status_code == HTTPStatus.BAD_REQUEST

    revoked = await client.delete(f"/api/v1/pools/docker/tokens/{row.id}")
    assert revoked.status_code == HTTPStatus.NO_CONTENT
    again = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=_as_runner(token))
    assert again.status_code == HTTPStatus.UNAUTHORIZED
    listed = (await client.get("/api/v1/pools")).json()
    assert all(not p["tokens"] for p in listed)
    assert (await client.delete(f"/api/v1/pools/docker/tokens/{row.id}")).status_code == HTTPStatus.NOT_FOUND


async def test_a_token_reaches_only_its_own_pools_runs(app: FastAPI, client: AsyncClient) -> None:
    run_id = await _run(client)
    other = _as_runner(await _token(app, "local"))
    own = _as_runner(await _token(app, "docker"))
    refused = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=other)
    assert refused.status_code == HTTPStatus.FORBIDDEN
    step = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=own)
    assert step.status_code == HTTPStatus.CREATED
    patched = await client.patch(f"/api/v1/steps/{step.json()['id']}", json={"status": "running"}, headers=other)
    assert patched.status_code == HTTPStatus.FORBIDDEN
    key = f"/api/v1/artifacts/runs/{run_id}/x/output.log"
    assert (await client.put(key, content=b"log", headers=other)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.put(key, content=b"log", headers=own)).status_code == HTTPStatus.NO_CONTENT
    outside = "/api/v1/artifacts/elsewhere/output.log"
    assert (await client.put(outside, content=b"log", headers=own)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.get("/api/v1/pools", headers=own)).status_code == HTTPStatus.FORBIDDEN  # a user route


async def test_last_used_moves_at_most_every_touch_interval(app: FastAPI) -> None:
    token = await _token(app, "local")
    assert await pool_tokens.pool_of(app.state.sessions, token, now=T0) == "local"
    await pool_tokens.pool_of(app.state.sessions, token, now=T0 + timedelta(seconds=1))
    (row,) = await _rows(app)
    assert pool_tokens.aware(row.last_used_at) == T0
    later = T0 + pool_tokens.TOUCH_EVERY
    await pool_tokens.pool_of(app.state.sessions, token, now=later)
    (row,) = await _rows(app)
    assert pool_tokens.aware(row.last_used_at) == later
