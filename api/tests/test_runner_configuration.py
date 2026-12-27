"""A runner configuration error, or an error of a workflow's code, pauses its run's pool until a person resumes it."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.core.activity_inputs import MisconfiguredPoolInput
from fact.core.audit_models import PoolAuditEntry
from fact.core.models import Notification, Run
from fact.worker.activities.control import ControlActivities
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import admin_cookie, cookie_headers
from sqlalchemy import select

POOL = "fact/docker"
PAUSE = "/api/v1/pools/fact/docker/pause"
LACKS = "harness claude-code needs CLAUDE_CODE_OAUTH_TOKEN: run `fact runner configure` on the machine"


@pytest.fixture
async def person(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Call as a factory admin signed in to the UI."""
    headers = cookie_headers(await admin_cookie(app), "http://test")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as c:
        yield c


@pytest.fixture
async def run_id(app: FastAPI, client: AsyncClient) -> str:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "gh:acme/widget#105", "workflow_type": "standard"}
    created = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    async with app.state.sessions() as session:
        (await session.get_one(Run, created)).pool = POOL  # as its start records it
        await session.commit()
    return created


async def _runner(app: FastAPI) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, POOL, "test")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc-1"}


async def _raise(client: AsyncClient, run_id: str, reason: str = LACKS) -> None:
    """Send the error as the worker's control activity does."""
    spec = MisconfiguredPoolInput(run_id=run_id, stage_id="implement", machine="pc-1", reason=reason)
    await ControlActivities("http://test", client).pause_misconfigured_pool(spec)


async def _hold(client: AsyncClient, run_id: str) -> dict | None:
    return (await client.get(f"/api/v1/runs/{run_id}/pool-hold")).json()["hold"]


async def _problems(client: AsyncClient) -> list[dict]:
    problems = (await client.get("/api/v1/projects/fact/problems")).json()
    return [p for p in problems if p["case"].startswith("pool_")]


async def test_a_runner_configuration_error_pauses_the_pool_until_a_person_resumes_it(
    app: FastAPI, client: AsyncClient, person: AsyncClient, run_id: str
) -> None:
    runner = await _runner(app)

    await _raise(client, run_id)

    until = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    shorter = await client.put(PAUSE, json={"until": until, "reason": "reserve"}, headers=runner)
    pause = shorter.json()["pause"]
    assert (shorter.json()["changed"], pause["paused_until"], pause["set_by"]) == (False, None, "fact")
    assert pause["reason"] == f"runner `pc-1`: {LACKS}"
    assert (await client.delete(PAUSE, headers=runner)).status_code == HTTPStatus.FORBIDDEN
    assert (await _hold(client, run_id))["pool"] == POOL

    assert (await person.delete(PAUSE)).is_success

    assert (await _hold(client, run_id), await _problems(client)) == (None, [])


async def _stored(app: FastAPI) -> list[str]:
    """Return the keys of the stored pauses of a pool."""
    async with app.state.sessions() as session:
        query = select(Notification.dedupe_key).where(Notification.notification_type == "pool_paused")
        return list(await session.scalars(query))


async def test_it_is_one_problem_and_one_notification_however_many_runs_meet_it(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _raise(client, run_id)
    await _raise(client, run_id)

    (problem,) = await _problems(client)
    assert (problem["case"], problem["severity"]) == ("pool_misconfigured", "error")
    assert problem["detail"] == f"runner `pc-1`: {LACKS}"
    assert await _stored(app) == [problem["dedupe_key"]]


async def test_it_is_in_the_audit_log_as_the_pools_with_the_machine_and_the_step(
    app: FastAPI, client: AsyncClient, run_id: str
) -> None:
    await _raise(client, run_id)

    async with app.state.sessions() as session:
        (entry,) = (await session.scalars(select(PoolAuditEntry))).all()
    assert (entry.pool, entry.run_id, entry.action) == (POOL, run_id, "pool.pause")
    assert entry.detail == {"machine": "pc-1", "step": "implement", "reason": LACKS}


async def test_a_workflow_code_error_pauses_the_pool_as_one_problem_naming_its_file_and_line(
    app: FastAPI, client: AsyncClient, person: AsyncClient, run_id: str
) -> None:
    file, line = ".fact/workflows/standard.py", 41
    reason = f"{file}, line {line}: TypeError: got an unexpected keyword argument 'level'"
    spec = MisconfiguredPoolInput(run_id=run_id, machine="pc-1", reason=reason, file=file, line=line)
    for _ in range(2):  # another run meets it too
        await ControlActivities("http://test", client).pause_misconfigured_pool(spec)

    assert (await client.delete(PAUSE, headers=await _runner(app))).status_code == HTTPStatus.FORBIDDEN
    (problem,) = await _problems(client)
    assert (problem["case"], problem["severity"], problem["paused_until"]) == ("pool_misconfigured", "error", None)
    assert problem["detail"] == reason  # no machine to fix
    assert (problem["refusal"]["class"], problem["refusal"]["file"], problem["refusal"]["line"]) == (
        "project",
        file,
        line,
    )
    assert await _stored(app) == [problem["dedupe_key"]]

    assert (await person.delete(PAUSE)).is_success
    assert await _problems(client) == []
    await _raise(client, run_id)  # a machine's error next: nothing of the code error is left on the pause
    assert (await _problems(client))[0]["refusal"] is None
