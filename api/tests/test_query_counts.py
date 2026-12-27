"""The statements the busiest requests run, where one or a column too many was a real share of the hosted database's traffic."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.core.models import Notification, Project
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import DAY1, WINDOW, _run, _step
from scheduler_env import add_run, connect_runner
from sqlalchemy import event, select

ENDED = "2026-11-29T10:00:00Z"  # a finished run counts once it started or ended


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


async def _with_every_signal(app: FastAPI, client: AsyncClient, name: str, run: int) -> None:
    """Make the list read all it may of `name`: a problem of one of its two runners, a ready task whose run failed."""
    key = f"gh:acme/{name}#1"
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == name))
        refused = {"title": "Docker", "severity": "warning", "dedupe_key": f"machine_refused:{name}:m1:docker"}
        session.add(Notification(project_id=project, notification_type="runner_problem", **refused))
        session.add(MirroredTask(key=key, project=name, state="open", labels=["fact:ready"], trust="trusted"))
        await session.commit()
    await connect_runner(app.state, f"{name}/docker", machine="m2")
    await add_run(client, run, key, "scheduler", project=name, status="finished", outcome="failed", ended_at=ENDED)


async def test_homes_problems_run_as_many_statements_however_many_projects_have_one(
    app: FastAPI, client: AsyncClient
) -> None:
    async def with_no_runner(*names: str) -> None:
        async with app.state.sessions() as session, session.begin():
            for project in await session.scalars(select(Project).where(Project.name.in_(names))):
                problem = {"notification_type": "no_runner", "severity": "error", "title": "No runner"}
                session.add(Notification(project_id=project.id, dedupe_key=f"no_runner:{project.name}", **problem))

    await with_no_runner("fact")
    with _statements(app) as few:
        assert len((await client.get("/api/v1/problems-to-fix")).json()) == 1
    names = [f"p{n}" for n in range(49)]
    async with app.state.sessions() as session, session.begin():
        session.add_all(Project(name=name, home_repo=f"acme/{name}") for name in names)
    await with_no_runner(*names)

    with _statements(app) as many:
        assert len((await client.get("/api/v1/problems-to-fix")).json()) == 50  # noqa: PLR2004

    assert len(many) == len(few), many


async def test_the_project_list_runs_as_many_statements_however_many_projects_it_lists(
    app: FastAPI, client: AsyncClient
) -> None:
    await _with_every_signal(app, client, "fact", 0)
    with _statements(app) as few:
        await client.get("/api/v1/projects")
    names = [f"p{n}" for n in range(1, 6)]
    async with app.state.sessions() as session:
        session.add_all(Project(name=name, home_repo=f"acme/{name}") for name in names)
        await session.commit()
    for run, name in enumerate(names, 1):
        await _with_every_signal(app, client, name, run)

    with _statements(app) as many:
        listed = (await client.get("/api/v1/projects")).json()

    assert len(listed) > len(names)
    assert len(many) == len(few), many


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
