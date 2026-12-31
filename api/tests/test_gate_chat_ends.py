"""How a gate's chat ends (`fact.api.gate_chat_ends`): with its gate, its draft discarded and its branch deleted."""

# ruff: noqa: F811 - fixtures imported from gate_chats_env by name

from http import HTTPStatus

import pytest
from chat_endings_env import proposal_state
from fact.api.gate_chat_ends import end_closed_gates
from fact.api.notification_resolve import task_released
from fact.core.action_steps import ACTION_KEY
from fact.core.models import Run, RunOutputRow
from fact.core.run_output_keys import ANSWERED, PROPOSAL_KEY
from fact.core.tasks import planning_branch
from fastapi import FastAPI
from gate_chats_env import (  # noqa: F401 - fixtures
    GATE,
    GATED,
    app,
    chat_url,
    gated,
    github,
    settings,
    start_chat,
    temporal,
)
from httpx import AsyncClient
from planning_env import (
    FakeGitHub,
    FakeTemporal,
    add_output,
    task_row,
)
from run_start_env import finish
from task_repo import PROJECT

ANSWERED_STEP = {"status": "finished", "outcome": "passed"}  # the gate's step, once its run took an answer
PLAN = {"create": [{"ref": "export", "title": "Version the exports"}], "subject": "replaced"}


@pytest.mark.parametrize("closed_by", ["answer", "run_end"])
async def test_a_gates_chat_ends_once_its_gate_is_answered_or_its_run_ends(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub, closed_by: str
) -> None:
    run_id, gate_step = await gated(app)
    chat = (await start_chat(client, run_id)).json()

    if closed_by == "answer":  # answered from the card, the chat or anywhere: its gate step finishes
        assert (await client.patch(f"/api/v1/steps/{gate_step}", json=ANSWERED_STEP)).status_code == HTTPStatus.OK
    else:
        await finish(client, run_id, "stopped")

    assert (await task_row(app, chat["key"]))[:2] == ("closed", "completed")
    async with app.state.sessions() as session:
        chat_run = await session.get(Run, chat["run"]["run_id"])
        assert chat_run is not None
        assert (chat_run.workflow_id, ANSWERED) in temporal.cancelled
    assert (
        await proposal_state(app, chat["run"]["run_id"]) == ANSWERED
    )  # what it did not commit is gone, its branch too
    assert github.deleted[0] == f"/repos/acme/home/git/refs/heads/{planning_branch(chat['key'])}"
    assert (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json() == []
    assert (await start_chat(client, run_id)).status_code == HTTPStatus.CONFLICT


async def test_a_gates_chat_goes_on_once_its_run_failed_and_ends_with_its_question(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, _ = await gated(app)
    item = {"run_id": run_id, "notification_type": "gate_waiting", "title": "asks"}
    await client.post("/api/v1/notifications", json=item | {"dedupe_key": f"{run_id}:gate:{GATE}"})
    await finish(client, run_id, "failed")

    opened = await start_chat(client, run_id)

    assert opened.status_code == HTTPStatus.CREATED, opened.text
    chat = opened.json()
    await end_closed_gates(app.state, PROJECT)
    assert (await task_row(app, chat["key"]))[0] == "open"
    async with app.state.sessions() as session:
        await task_released(session, GATED)  # its label removed on GitHub
        await session.commit()
    await end_closed_gates(app.state, PROJECT)
    assert (await task_row(app, chat["key"]))[0] == "closed"
    assert [reason for _, reason in temporal.cancelled] == [ANSWERED]


async def test_a_draft_a_chat_left_is_discarded_with_its_branch_once_its_gate_is_answered(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    run_id, gate_step = await gated(app)
    chat = (await start_chat(client, run_id)).json()
    await add_output(app, chat["run"]["run_id"], PROPOSAL_KEY, PLAN)
    await finish(client, chat["run"]["run_id"], "stopped")  # idle: its draft waits for the next message
    held = (await client.get(chat_url(run_id))).json()

    await client.patch(f"/api/v1/steps/{gate_step}", json=ANSWERED_STEP)

    assert (held["holds_plan"], held["running"]) == (True, False)  # its card asks before it discards the plan
    assert temporal.cancelled == []
    assert await proposal_state(app, chat["run"]["run_id"]) == ANSWERED
    assert github.deleted[0] == f"/repos/acme/home/git/refs/heads/{planning_branch(chat['key'])}"
    assert (await client.get(chat_url(run_id))).json()["holds_plan"] is False


async def test_a_chat_committing_its_plan_is_not_stopped_by_the_gate_its_commit_closes(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    run_id, gate_step = await gated(app)
    chat = (await start_chat(client, run_id)).json()
    await add_output(app, chat["run"]["run_id"], PROPOSAL_KEY, PLAN)
    step = {"step_id": "tasks", "label": "Write the tasks", "state": "running"}
    action = {"label": "Commit plan", "started_at": "2026-11-01T00:00:00Z", "steps": [step]}
    await add_output(app, chat["run"]["run_id"], ACTION_KEY, action)

    await client.patch(f"/api/v1/steps/{gate_step}", json=ANSWERED_STEP)

    assert (temporal.cancelled, github.deleted) == ([], [])
    assert (await task_row(app, chat["key"]))[0] == "closed"
    await finish(client, chat["run"]["run_id"], "stopped")  # the commit failed after all: its end discards the draft
    assert await proposal_state(app, chat["run"]["run_id"]) == ANSWERED
    assert github.deleted  # only now


async def test_an_answered_gate_keeps_its_chats_branch_while_its_fact_pr_is_in_review(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, github: FakeGitHub
) -> None:
    run_id, gate_step = await gated(app)
    chat = (await start_chat(client, run_id)).json()
    pr = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12"}
    async with app.state.sessions() as session, session.begin():  # its commit opened one, from the chat's branch
        opened = RunOutputRow(run_id=chat["run"]["run_id"], key="change_set", output_type="change_set")
        opened.state, opened.data = "open", {"prs": [pr]}
        session.add(opened)
    await finish(client, chat["run"]["run_id"])
    going_on = await start_chat(client, run_id, "And the docs?")
    assert going_on.status_code == HTTPStatus.CREATED, going_on.text

    await client.patch(f"/api/v1/steps/{gate_step}", json=ANSWERED_STEP)

    assert [reason for _, reason in temporal.cancelled] == [ANSWERED]
    assert (await task_row(app, chat["key"]))[0] == "closed"
    assert github.deleted == []
