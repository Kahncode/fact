"""
A chat's session prepared while the person types (`fact.api.prepared_sessions`), and the first message taking it.

The planning world of `planning_env`, with a runner of `acme`'s pool connected unless a test says otherwise.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.prepared_session_models import PreparedSession
from fact.core.prepared_sessions import PREPARE_WORKFLOW, PREPARED_BRANCH, PREPARED_TTL, PrepareInput
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import ISSUE, FakeTemporal, add_output, new_task, plan, planner_settings, planning_app
from run_start_env import finish
from scheduler_env import connect_runner
from sqlalchemy import func, select, update
from task_repo import PROJECT


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        await connect_runner(application.state)
        yield application


async def _prepare(client: AsyncClient, key: str | None = None) -> bool:
    body = {"task_key": key} if key is not None else None
    response = await client.post(f"/api/v1/projects/{PROJECT}/chat/prepare", json=body)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()["prepared"]


def _prepares(temporal: FakeTemporal) -> list[PrepareInput]:
    return [spec for wf_type, spec in temporal.started if wf_type == PREPARE_WORKFLOW]  # type: ignore[misc]


async def _runs(app: FastAPI) -> int:
    async with app.state.sessions() as session:
        return await session.scalar(select(func.count()).select_from(Run)) or 0


async def test_typing_prepares_one_session_with_no_task_or_run_and_the_first_message_takes_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert await _prepare(client)
    assert await _prepare(client)  # another keystroke, or another tab: the same session

    (spec,) = _prepares(temporal)
    assert spec.workflow == "plan"
    assert {repo.branch for repo in spec.run.repos} == {PREPARED_BRANCH}  # until the message names its task
    assert await _runs(app) == 0
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()["tasks"]
    assert listed == []  # no task either

    first = await new_task(client)

    assert first["run"]["run_id"] == spec.run.run_id  # its run takes the prepared workspace and agent
    second = await new_task(client)  # the next chat prepares its own
    assert second["run"]["run_id"] != spec.run.run_id


async def test_a_prepared_session_not_taken_in_time_is_replaced_and_never_taken(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert await _prepare(client)
    async with app.state.sessions() as session:
        await session.execute(update(PreparedSession).values(created_at=utcnow() - PREPARED_TTL - timedelta(seconds=1)))
        await session.commit()
    stale = _prepares(temporal)[0].run.run_id

    started = await new_task(client)

    assert started["run"]["run_id"] != stale  # its workspace is removed by then: the run prepares its own
    assert await _prepare(client)
    assert [s.run.run_id for s in _prepares(temporal)][-1] != stale


async def test_a_drafts_preparation_restores_its_branch_and_session_and_its_message_takes_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    stopped = await new_task(client)
    run_id = stopped["run"]["run_id"]
    await add_output(app, run_id, "session", {"run_id": run_id, "stage_id": "plan", "session_id": "s-1"})
    await finish(client, run_id, "stopped")

    assert await _prepare(client, stopped["key"])

    (spec,) = _prepares(temporal)
    assert spec.run.task.key == stopped["key"]
    assert spec.run.resumed_session is not None
    assert spec.run.resumed_session.session_id == "s-1"
    assert {repo.branch for repo in spec.run.repos} == {"fact/plan/fact-acme-plan-1"}  # the work branch
    resumed = await plan(client, stopped["key"], "Leave archived items out.")
    assert resumed.json()["run"]["run_id"] == spec.run.run_id


async def test_a_tasks_chat_is_prepared_as_its_page_opens_and_opening_another_chat_replaces_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    assert await _prepare(client)  # a new chat
    assert await _prepare(client, ISSUE)  # then Plan on an issue with no planning run: its page replaces it

    new, issue = _prepares(temporal)
    assert issue.run.task.key == ISSUE
    assert {repo.branch for repo in issue.run.repos} != {PREPARED_BRANCH}
    assert await _runs(app) == 0
    first = await new_task(client)
    assert first["run"]["run_id"] not in {new.run.run_id, issue.run.run_id}  # the new chat's session was replaced
    planned = await plan(client, ISSUE, "Do we need an app or just a token?")
    assert planned.json()["run"]["run_id"] == issue.run.run_id  # the first message takes the task's


async def test_with_no_free_runner_nothing_is_prepared_and_the_message_works_as_before(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await connect_runner(app.state, free=0)

    assert not await _prepare(client)

    assert _prepares(temporal) == []
    assert (await new_task(client))["run"]["workflow_type"] == "plan"
