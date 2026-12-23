"""What a committed plan does with its task beyond the tracker writes (`fact.api.routers.plan_endings`)."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from chat_endings_env import HELD, NEEDS_HUMAN, PR, TASK_PATH, add_run, gated, hold
from fact.core.plan_subjects import REPLACED_STOP, WAITS_STOP
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import MirrorGitHub
from planning_env import FakeTemporal, planner_settings, planning_app
from run_start_env import finish, start
from task_repo import LATER

ENDING = f"{TASK_PATH}/plan-ending"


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
        yield application


async def test_replaced_stops_the_run_at_its_gate_closes_its_prs_and_keeps_its_branch(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    at_gate = await gated(app, client)
    acme_github.pulls[PR] = "open"

    ended = await client.post(ENDING, json={"run_id": plan["id"], "subject": "replaced"})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert temporal.cancelled == [(at_gate["workflow_id"], REPLACED_STOP)]  # never the committing run
    assert acme_github.pulls[PR] == "closed"
    assert ended.json()["closed_prs"] == [f"acme/app#{PR}"]
    assert not [path for _, path, _ in acme_github.requests if "/git/" in path]  # its branch stays


async def test_waits_releases_the_hold_ends_the_gated_run_and_the_next_run_gets_the_instructions(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    at_gate = await gated(app, client)
    answer = {"action": "reschedule", "instructions": "Build on the new export API."}

    ended = await client.post(ENDING, json={"run_id": plan["id"], "subject": "waits", "answer": answer})

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert temporal.cancelled == [(at_gate["workflow_id"], WAITS_STOP)]
    assert NEEDS_HUMAN not in acme_github.issues[LATER].labels
    assert acme_github.pulls == {}  # nothing closed: its PRs are the next run's
    await finish(client, plan["id"], "succeeded")
    await finish(client, at_gate["id"], "stopped")
    started = await start(client, task_key=HELD)
    assert started.status_code == HTTPStatus.CREATED, started.text
    assert [i.text for i in temporal.started[-1][1].instructions] == ["Build on the new export API."]


async def test_goes_on_gives_the_answer_and_only_the_committing_run_may_ask(
    client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    hold(acme_github)
    plan = await add_run(client, "plan-1", "plan", "running")
    work = await add_run(client, "impl-1", "manual", "running")
    drop = {"run_id": plan["id"], "subject": "goes_on", "answer": {"action": "drop"}}

    refused = await client.post(ENDING, json={**drop, "run_id": work["id"]})  # no planning run
    dropped = await client.post(ENDING, json=drop)
    again = await client.post(ENDING, json=drop)  # the activity's retry

    assert refused.status_code == HTTPStatus.CONFLICT
    assert dropped.status_code == HTTPStatus.OK, dropped.text
    assert again.status_code == HTTPStatus.OK, again.text
    issue = acme_github.issues[LATER]
    assert (issue.state, issue.reason) == ("closed", "not_planned")
    assert len([n for n, _ in acme_github.comments if n == LATER]) == 1  # dropped once
