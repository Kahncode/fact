"""
A gate's chat (`fact.api.gate_chats`, `fact.api.routers.gate_chats`): one per gate, on a branch of its own.

Its page opens with no run, the person's first message starts it, it is listed in Chats while its gate is open
(how it ends: `test_gate_chat_ends`).

The world is `gate_chats_env`'s: `acme` on pool `local`, a fake Temporal.
"""

# ruff: noqa: F811 - fixtures imported from gate_chats_env by name

import asyncio
from http import HTTPStatus
from typing import Any

import pytest
from fact.api import start_task
from fact.core.models import Project, Run, Step
from fact.core.payload_text import UNTRUSTED_CLOSE
from fact.core.prepared_sessions import PREPARE_WORKFLOW
from fact.core.tasks import planning_branch
from fact.core.tasks.work_branches import PLANNING_PREFIX
from fastapi import FastAPI
from gate_chats_env import (  # noqa: F401 - fixtures
    ASKED,
    FIRST,
    GATE,
    GATED,
    QUESTION,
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
    FakeTemporal,
    new_task,
    task_row,
)
from run_start_env import finish
from scheduler_env import connect_runner
from sqlalchemy import select
from task_repo import PROJECT


async def test_a_projects_chat_is_never_taken_for_the_built_in_one_of_a_gate(app: FastAPI, client: AsyncClient) -> None:
    run_id, _ = await gated(app)

    own = (await new_task(client))["run"]
    gates = (await start_chat(client, run_id)).json()

    assert own["workflow_type"] == "chat"
    async with app.state.sessions() as session:
        runs = {run.id: run for run in await session.scalars(select(Run))}
    assert (runs[own["run_id"]].built_in, runs[gates["run_id"]].built_in) == (False, True)


async def test_chat_opens_empty_and_its_first_message_starts_one_session_per_gate_for_its_project(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, _ = await gated(app)
    empty = (await client.get(chat_url(run_id))).json()  # the page opens before any run: nothing started
    assert (empty["run_id"], empty["question"], temporal.started) == (None, ASKED, [])

    opened = await start_chat(client, run_id)

    assert opened.status_code == HTTPStatus.CREATED, opened.text
    chat = opened.json()
    assert (chat["key"], chat["project"], chat["running"]) == (
        f"fact:{PROJECT}/gate-{run_id}.{GATE}",
        PROJECT,
        True,
    )
    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.project, spec.built_in) == ("gate_chat", PROJECT, True)  # the project's own run
    assert (spec.runner_pool, temporal.queues[-1]) == (f"{PROJECT}/local", f"builtin-{PROJECT}")
    own_branch = planning_branch(chat["key"])
    assert {(repo.full_name, repo.branch) for repo in spec.repos} == {("acme/home", own_branch)}
    assert (spec.task_branch, spec.plan_task) == ("fact/gh-7", GATED)  # the gated run's: read, and planned for
    assert ASKED in spec.opening_context
    assert spec.task.title == GATED  # its task's title, a key until the mirror holds the task
    assert spec.resume_message is not None
    assert spec.resume_message.text == FIRST  # the first turn's prompt
    # the CI log is data: its attempt to close the block is escaped, so one block closes, after it
    assert spec.opening_context.count(UNTRUSTED_CLOSE) == spec.opening_context.count("<untrusted-data>")
    async with app.state.sessions() as session:
        started = await session.get(Run, chat["run_id"])
        acme = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert started is not None
        assert (started.project_id, started.built_in) == (acme, True)  # its cost is the project's

    again = await start_chat(
        client, run_id, "And the token's scope?"
    )  # its run is open: the message goes to its session

    assert again.status_code == HTTPStatus.CONFLICT
    assert len(temporal.started) == 1
    read = (await client.get(chat_url(run_id))).json()
    assert (read["run_id"], read["gate_open"], read["question"]) == (chat["run_id"], True, ASKED)
    listed = {c["key"]: c["workflow"] for c in (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json()}
    assert listed == {chat["key"]: "gate"}


async def test_a_choices_chat_names_its_two_buttons_as_its_gate_does(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, gate_step = await gated(app)
    async with app.state.sessions() as session:
        gate = await session.get_one(Step, gate_step)
        details = {"summary": QUESTION, "approve_label": "Deploy", "decline_label": "Don't deploy"}
        gate.outputs = {"gate_id": GATE, "details": details}
        await session.commit()

    opened = (await start_chat(client, run_id)).json()

    assert (opened["approve_label"], opened["decline_label"]) == ("Deploy", "Don't deploy")
    assert "Its two buttons: `Deploy` (`approve`)" in temporal.started[-1][1].opening_context


async def test_opening_a_gates_chat_prepares_its_session_once_and_the_first_message_takes_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, _ = await gated(app)
    await connect_runner(app.state)

    for _ in range(2):  # the page opened twice, or in two tabs: one session
        asked = await client.post(f"{chat_url(run_id)}/prepare")
        assert asked.status_code == HTTPStatus.OK, asked.text
        assert asked.json()["prepared"]

    ((workflow_type, prepared),) = temporal.started
    assert workflow_type == PREPARE_WORKFLOW
    assert prepared.workflow == "gate_chat"
    (branch,) = {repo.branch for repo in prepared.run.repos}
    assert branch.startswith(PLANNING_PREFIX)  # as its run's
    assert (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json() == []  # no chat before its message
    started = (await start_chat(client, run_id)).json()
    assert started["run_id"] == prepared.run.run_id


async def test_two_first_messages_at_once_open_one_chat_and_leave_its_task_to_it(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, _ = await gated(app)
    assert (await start_chat(client, run_id)).status_code == HTTPStatus.CREATED  # makes the chat's task, once
    key = (await client.get(chat_url(run_id))).json()["key"]
    await finish(client, (await client.get(chat_url(run_id))).json()["run_id"], "stopped")
    both, placed = asyncio.Barrier(2), start_task.place

    async def together(*args: Any) -> Any:  # noqa: ANN401 - both starts found no run going
        async with asyncio.timeout(10):
            await both.wait()
        return await placed(*args)

    monkeypatch.setattr(start_task, "place", together)
    answers = await asyncio.gather(start_chat(client, run_id, "one"), start_chat(client, run_id, "two"))

    assert sorted(a.status_code for a in answers) == [HTTPStatus.CREATED, HTTPStatus.CONFLICT]
    assert (await task_row(app, key))[0] == "open"  # the refused start leaves the task the other one's run works on
