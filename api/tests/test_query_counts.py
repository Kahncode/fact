"""The statements the busiest requests run, where one or a column too many was a real share of the hosted database's traffic."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.core.models import Project
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import DAY1, WINDOW, _run, _step
from sqlalchemy import event, select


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


@pytest.mark.parametrize("path", ["insights", "workflows/task/insights"])
async def test_insights_read_no_step_column_their_numbers_do_not_use(
    app: FastAPI, client: AsyncClient, path: str
) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        session.add(_run("r1", 1, project_id=project, started_at=DAY1, ended_at=DAY1 + timedelta(hours=1)))
        await session.flush()
        session.add(_step("r1", "implement", 60, "1", inputs={"a": 1}, outputs={"b": 2}))
        await session.commit()

    with _statements(app) as found:
        response = await client.get(f"/api/v1/projects/fact/{path}", params=WINDOW)

    assert response.status_code == HTTPStatus.OK, response.text
    assert any("steps.tokens_in" in statement for statement in found), found  # the steps were read
    heavy = ("inputs", "outputs", "instructions", "log_ref", "transcript_ref", "changes_ref")
    read = [column for column in heavy if any(f"steps.{column}" in statement for statement in found)]
    assert read == []
