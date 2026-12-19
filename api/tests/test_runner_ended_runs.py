"""
`POST /api/v1/runner/ended-runs`: a runner learns which of the runs it holds a workspace of have ended, its own pools' only.

Project `fact` of the test settings runs on its pool `fact/docker`; the factory project's runs are on `_factory/local`.
"""

from datetime import UTC, datetime
from http import HTTPStatus

from fact.api.auth import pool_tokens
from fact.core.enums import RunStatus
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient

ENDED_AT = datetime(2026, 1, 1, tzinfo=UTC)
URL = "/api/v1/runner/ended-runs"


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "pc")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}


async def _run(client: AsyncClient, app: FastAPI, project: str, workflow_id: str, *, ended: bool) -> str:
    body = {"workflow_id": workflow_id, "project": project, "task_key": "M1-03", "workflow_type": "task"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    if ended:
        async with app.state.sessions() as session:
            run = await session.get(Run, run_id)
            assert run is not None
            run.status, run.ended_at = RunStatus.FINISHED, ENDED_AT
            await session.commit()
    return run_id


async def test_a_runner_learns_of_its_own_pools_ended_runs_only(app: FastAPI, client: AsyncClient) -> None:
    ended = await _run(client, app, "fact", "wf-1", ended=True)
    still_open = await _run(client, app, "fact", "wf-2", ended=False)
    other_pool = await _run(client, app, "_factory", "wf-3", ended=True)
    asked = {"run_ids": [ended, still_open, other_pool, "unknown"]}

    answer = await client.post(URL, json=asked, headers=await _runner(app, "fact/docker"))

    assert answer.status_code == HTTPStatus.OK, answer.text
    runs = answer.json()["runs"]
    assert [(r["run_id"], datetime.fromisoformat(r["ended_at"])) for r in runs] == [(ended, ENDED_AT)]
    other = await client.post(URL, json=asked, headers=await _runner(app, "_factory/local"))
    assert [r["run_id"] for r in other.json()["runs"]] == [other_pool]
