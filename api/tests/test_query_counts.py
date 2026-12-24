"""The statements the busiest requests run, where one too many was a real share of the hosted database's traffic."""

from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus

from fact.api.auth import pool_tokens
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import event


@contextmanager
def _statements(app: FastAPI) -> Iterator[list[str]]:
    engine = app.state.sessions.kw["bind"].sync_engine
    found: list[str] = []

    def record(_conn: object, _cursor: object, statement: str, *_: object) -> None:
        found.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield found
    finally:
        event.remove(engine, "before_cursor_execute", record)


async def test_a_runners_live_output_notice_checks_its_pool_with_one_statement(
    app: FastAPI, client: AsyncClient
) -> None:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, "fact/docker", "test")).token
    runner = {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"}
    notice = {"key": f"runs/{run_id}/implement/1/events.jsonl"}
    await client.post("/api/v1/artifact-writes", json=notice, headers=runner)  # the token is looked up once

    with _statements(app) as found:
        response = await client.post("/api/v1/artifact-writes", json=notice, headers=runner)

    assert response.status_code == HTTPStatus.OK, response.text
    assert len(found) == 1, found


async def test_the_project_list_runs_as_many_statements_however_many_projects_it_lists(
    app: FastAPI, client: AsyncClient
) -> None:
    with _statements(app) as found:
        listed = (await client.get("/api/v1/projects")).json()

    assert len(listed) > 1
    reads = ["projects with their organizations", "their repositories", "their open runs"]
    assert len(found) == len(reads), found
