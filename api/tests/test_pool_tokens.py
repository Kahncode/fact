"""
Pool tokens: shown once and stored hashed, refused once revoked, and reaching only their own pool's runs.

A token is one runner: its first heartbeat binds it to its machine, the pools read lists it with what its heartbeat
says (or as waiting to connect), and a runner revokes its own.

A pool is keyed `<project>/<pool>`. Project `fact` of the test settings declares its pool `docker` in its
`.fact/project.yaml` (`fact/docker`); `acme`, registered here too, declares a pool `docker` of its own
(`acme/docker`), and the factory's own pool is the settings' `local` (`_factory/local`).
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api.auth import pool_tokens
from fact.api.event_topics import Topic
from fact.core.auth_models import PoolToken
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from task_repo import PROJECT_YAML, write

MACHINE = {"X-Fact-Machine-Id": "machine-1"}
T0 = datetime(2026, 1, 1, tzinfo=UTC)
STEP = {"stage_id": "implement", "executor": "agent", "attempt": 1, "queued_at": T0.isoformat()}
FACT_POOL, ACME_POOL, FACTORY_POOL = "fact/docker", "acme/docker", "_factory/local"


@pytest.fixture
def more_projects(tmp_path: Path) -> str:
    """Project `acme`, with a pool `docker` of its own: the same name as fact's, another owner."""
    acme = tmp_path / "acme"
    pools = "pools:\n  - {name: docker}\nrunner_pool: docker\n"
    write(acme, {".fact/project.yaml": PROJECT_YAML.replace("runner_pool: local\n", pools)})
    return f"  - name: acme\n    home: acme/home\n    path: {acme.as_posix()}\n"


def _as_runner(*tokens: str) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {tokens[0]}", **MACHINE}
    if len(tokens) > 1:
        headers["X-Fact-Pool-Tokens"] = ",".join(tokens[1:])
    return headers


async def _run(client: AsyncClient, project: str = "fact") -> str:
    body = {"workflow_id": f"wf-{project}", "project": project, "task_key": "M1-03", "workflow_type": "task"}
    response = await client.post("/api/v1/run-records", json=body)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _token(app: FastAPI, pool: str) -> str:
    async with app.state.sessions() as session:
        return (await pool_tokens.create(session, pool, "test")).token


async def _rows(app: FastAPI) -> list[PoolToken]:
    async with app.state.sessions() as session:
        return list(await session.scalars(select(PoolToken)))


def _tokens(listed: list[dict[str, Any]], pool: str) -> list[dict[str, Any]]:
    return next(p for p in listed if p["name"] == pool)["tokens"]


async def test_a_token_is_shown_once_and_only_its_hash_is_stored(app: FastAPI, client: AsyncClient) -> None:
    created = await client.post("/api/v1/pools/fact/docker/tokens", json={"name": "my pc"})
    assert created.status_code == HTTPStatus.CREATED
    token = created.json()["token"]
    (row,) = await _rows(app)
    assert (row.pool, row.token_hash) == (FACT_POOL, pool_tokens.token_hash(token))
    assert token not in {row.name, row.pool, row.token_hash}
    listed = await client.get("/api/v1/pools")
    assert token not in listed.text
    assert _tokens(listed.json(), FACT_POOL) == [created.json()["record"]]
    assert _tokens((await client.get("/api/v1/pools/fact")).json(), FACT_POOL) == [created.json()["record"]]
    assert {p["name"] for p in (await client.get("/api/v1/pools/acme")).json()} == {ACME_POOL}  # its own alone
    for pool in ("nowhere", "local"):  # no such pool, and the factory's pool, which fact does not own
        missing = await client.post(f"/api/v1/pools/fact/{pool}/tokens", json={"name": "x"})
        assert missing.status_code == HTTPStatus.NOT_FOUND
    factory = await client.post("/api/v1/pools/_factory/local/tokens", json={"name": "pc"})  # a factory admin's
    assert (factory.status_code, factory.json()["record"]["pool"]) == (HTTPStatus.CREATED, FACTORY_POOL)


async def test_a_used_token_records_when_and_a_revoked_one_is_refused(app: FastAPI, client: AsyncClient) -> None:
    run_id = await _run(client)
    token = await _token(app, FACT_POOL)
    (row,) = await _rows(app)
    assert row.last_used_at is None
    used = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=_as_runner(token))
    assert used.status_code == HTTPStatus.CREATED, used.text
    (row,) = await _rows(app)
    assert row.last_used_at is not None
    no_machine = {"Authorization": f"Bearer {token}"}
    assert (
        await client.post("/api/v1/runner/temporal-token", headers=no_machine)
    ).status_code == HTTPStatus.BAD_REQUEST

    assert (await client.delete(f"/api/v1/pools/acme/docker/tokens/{row.id}")).status_code == HTTPStatus.NOT_FOUND
    revoked = await client.delete(f"/api/v1/pools/fact/docker/tokens/{row.id}")
    assert revoked.status_code == HTTPStatus.NO_CONTENT
    again = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=_as_runner(token))
    assert again.status_code == HTTPStatus.UNAUTHORIZED
    listed = (await client.get("/api/v1/pools")).json()
    assert all(not p["tokens"] for p in listed)
    assert (await client.delete(f"/api/v1/pools/fact/docker/tokens/{row.id}")).status_code == HTTPStatus.NOT_FOUND


async def test_a_renamed_token_keeps_working(app: FastAPI, client: AsyncClient) -> None:
    token = await _token(app, FACT_POOL)
    (row,) = await _rows(app)

    renamed = await client.patch(f"/api/v1/pools/fact/docker/tokens/{row.id}", json={"name": " liquid "})

    assert (renamed.status_code, renamed.json()["name"]) == (HTTPStatus.OK, "liquid")
    ((listed,),) = [_tokens((await client.get("/api/v1/pools/fact")).json(), FACT_POOL)]
    assert (listed["id"], listed["name"]) == (row.id, "liquid")
    assert (await client.get("/api/v1/runner/projects", headers=_as_runner(token))).status_code == HTTPStatus.OK
    other = await client.patch(f"/api/v1/pools/acme/docker/tokens/{row.id}", json={"name": "x"})  # not acme's
    assert other.status_code == HTTPStatus.NOT_FOUND


async def test_a_token_reaches_only_its_own_pools_runs(app: FastAPI, client: AsyncClient) -> None:
    run_id = await _run(client)
    other = _as_runner(await _token(app, FACTORY_POOL))
    own = _as_runner(await _token(app, FACT_POOL))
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


async def test_a_token_of_one_projects_pool_is_refused_for_another_projects_pool_and_runs(
    app: FastAPI, client: AsyncClient
) -> None:
    """`acme/docker` and `fact/docker` share a name but not an owner: a token of one reaches nothing of the other."""
    fact_run = await _run(client)
    acme = _as_runner(await _token(app, ACME_POOL))

    assert (await client.post(f"/api/v1/runs/{fact_run}/steps", json=STEP, headers=acme)).status_code == 403  # noqa: PLR2004
    beat = {"machine_id": "machine-1", "pools": [{"pool": FACT_POOL, "slots": 1, "free": 1}]}
    assert (await client.put("/api/v1/runner/heartbeat", json=beat, headers=acme)).status_code == 403  # noqa: PLR2004
    pause = {"until": "2099-01-01T00:00:00Z", "reason": "five_hour at 91%"}
    assert (await client.put("/api/v1/pools/fact/docker/pause", json=pause, headers=acme)).status_code == 403  # noqa: PLR2004
    assert {p["name"] for p in (await client.get("/api/v1/runner/projects", headers=acme)).json()} == {
        "acme",
        "_factory",  # the factory project is on every pool: its AI edit runs on its subject's
    }
    own = {"machine_id": "machine-1", "pools": [{"pool": ACME_POOL, "slots": 1, "free": 1}]}
    assert (await client.put("/api/v1/runner/heartbeat", json=own, headers=acme)).status_code == HTTPStatus.OK


async def test_one_runner_with_the_tokens_of_two_pools_reaches_the_runs_of_both(
    app: FastAPI, client: AsyncClient
) -> None:
    fact_run, acme_run = await _run(client), await _run(client, "acme")
    both = _as_runner(await _token(app, FACT_POOL), await _token(app, ACME_POOL))
    for run_id in (fact_run, acme_run):
        step = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP, headers=both)
        assert step.status_code == HTTPStatus.CREATED, step.text
    pools = [{"pool": FACT_POOL, "slots": 1, "free": 0}, {"pool": ACME_POOL, "slots": 2, "free": 2}]
    beat = await client.put("/api/v1/runner/heartbeat", json={"machine_id": "machine-1", "pools": pools}, headers=both)
    assert beat.status_code == HTTPStatus.OK
    assert {p["name"] for p in (await client.get("/api/v1/runner/projects", headers=both)).json()} == {
        "_factory",
        "acme",
        "fact",
    }
    revoked = both | {"X-Fact-Pool-Tokens": "fact_pool_unknown"}  # any token not valid refuses the request
    assert (await client.get("/api/v1/runner/projects", headers=revoked)).status_code == HTTPStatus.UNAUTHORIZED


async def test_last_used_moves_at_most_every_touch_interval(app: FastAPI) -> None:
    token = await _token(app, FACT_POOL)
    assert (await pool_tokens.use(app.state.sessions, token, now=T0)).pool == FACT_POOL  # type: ignore[union-attr]
    await pool_tokens.use(app.state.sessions, token, now=T0 + timedelta(seconds=1))
    (row,) = await _rows(app)
    assert pool_tokens.aware(row.last_used_at) == T0
    later = T0 + pool_tokens.TOUCH_EVERY
    await pool_tokens.use(app.state.sessions, token, now=later)
    (row,) = await _rows(app)
    assert pool_tokens.aware(row.last_used_at) == later


async def _beat(client: AsyncClient, token: str, machine: str = "machine-1", **pool: object) -> int:
    body = {"machine_id": machine, "pools": [{"pool": FACT_POOL, "slots": 2, "free": 1, **pool}]}
    headers = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}
    return (await client.put("/api/v1/runner/heartbeat", json=body, headers=headers)).status_code


async def test_a_tokens_first_heartbeat_binds_it_to_its_machine_and_another_machine_is_refused(
    app: FastAPI, client: AsyncClient
) -> None:
    token = await _token(app, FACT_POOL)
    elsewhere = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-2"}
    assert (await client.get("/api/v1/runner/projects", headers=elsewhere)).status_code == HTTPStatus.OK  # not bound

    assert await _beat(client, token) == HTTPStatus.OK

    (row,) = await _rows(app)
    assert row.machine_id == "machine-1"
    assert await _beat(client, token, "machine-2") == HTTPStatus.FORBIDDEN
    refused = await client.get("/api/v1/runner/projects", headers=elsewhere)  # any runner call, not only the heartbeat
    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert "a token of its own" in refused.json()["detail"]
    assert await _beat(client, token) == HTTPStatus.OK


async def test_the_pools_read_shows_each_runner_from_its_heartbeat_and_a_token_never_used_as_waiting(
    app: FastAPI, client: AsyncClient
) -> None:
    run_id = await _run(client)
    async with app.state.sessions() as session:
        task = MirroredTask(key="M1-03", project="fact", title="Bind tokens to machines")
        session.add(task)
        await session.flush()
        (await session.get_one(Run, run_id)).task_id = task.id
        await session.commit()
    token = await _token(app, FACT_POOL)
    waiting = (await client.post("/api/v1/pools/fact/docker/tokens", json={"name": "Runner 2"})).json()["record"]
    value = "sk-secret-value"  # pragma: allowlist secret
    assert await _beat(client, token, missing_secrets=[f"CODEX_API_KEY={value}"]) == HTTPStatus.UNPROCESSABLE_CONTENT
    beat = {"runs": [run_id], "version": "0.9.0", "missing_secrets": ["CODEX_API_KEY"], "type": "local"}
    assert await _beat(client, token, **beat) == HTTPStatus.OK

    listed = await client.get("/api/v1/pools/fact")

    pool = next(p for p in listed.json() if p["name"] == FACT_POOL)
    (runner,) = pool["connections"]
    assert {k: runner[k] for k in ("name", "machine_id", "connected", "type", "slots", "free", "version")} == {
        "name": "test",
        "machine_id": "machine-1",
        "connected": True,
        "type": "local",
        "slots": 2,
        "free": 1,
        "version": "0.9.0",
    }
    assert runner["missing_secrets"] == ["CODEX_API_KEY"]
    assert runner["runs"] == [{"id": run_id, "task_key": "M1-03", "title": "Bind tokens to machines"}]
    assert pool["waiting"] == [waiting]  # made, never joined: "Waiting to connect"
    assert (pool["pool_type"], pool["max_concurrent_runs"], pool["pause"]) == ("runners", 3, None)
    assert value not in listed.text
    factory = next(p for p in (await client.get("/api/v1/pools")).json() if p["name"] == FACT_POOL)
    assert factory["connections"] == pool["connections"]


async def test_a_runner_revokes_the_token_it_calls_with_and_nothing_else(app: FastAPI, client: AsyncClient) -> None:
    mine, other_pool, same_pool = (
        await _token(app, FACT_POOL),
        await _token(app, ACME_POOL),
        await _token(app, FACT_POOL),
    )
    assert await _beat(client, mine) == HTTPStatus.OK
    both = _as_runner(mine, other_pool)

    revoked = await client.delete("/api/v1/runner/token", headers=both)

    assert revoked.status_code == HTTPStatus.NO_CONTENT
    rows = {r.token_hash: r for r in await _rows(app)}
    assert rows[pool_tokens.token_hash(mine)].revoked_at is not None
    assert rows[pool_tokens.token_hash(other_pool)].revoked_at is None
    assert rows[pool_tokens.token_hash(same_pool)].revoked_at is None
    assert (
        await client.get("/api/v1/runner/projects", headers=_as_runner(mine))
    ).status_code == HTTPStatus.UNAUTHORIZED
    assert (await client.get("/api/v1/runner/projects", headers=_as_runner(other_pool))).status_code == HTTPStatus.OK
    pool = next(p for p in (await client.get("/api/v1/pools")).json() if p["name"] == FACT_POOL)
    assert pool["connections"] == []  # the runner it was is listed no more
    assert (await client.delete("/api/v1/runner/token")).status_code == HTTPStatus.FORBIDDEN  # no pool token


async def test_a_machine_connecting_to_a_pool_hints_its_project_down_the_stream(
    app: FastAPI, client: AsyncClient
) -> None:
    """Connect a runner turns Connected at its first heartbeat; the heartbeats after it, while connected, hint nothing."""
    token = await _token(app, FACT_POOL)
    hints = app.state.broker.subscribe([Topic.parse("project:fact")])

    assert await _beat(client, token) == HTTPStatus.OK
    assert await _beat(client, token) == HTTPStatus.OK

    (hint,) = [hints.queue.get_nowait() for _ in range(hints.queue.qsize())]
    assert hint is not None
    assert (hint.type, hint.project) == ("project", "fact")
