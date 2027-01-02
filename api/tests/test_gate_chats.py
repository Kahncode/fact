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
from fact.api import gate_chats, start_task
from fact.core.activity_contract import workflow_queue
from fact.core.models import Project, Run, Step
from fact.core.payload_text import UNTRUSTED_CLOSE
from fact.core.prepared_sessions import PREPARE_WORKFLOW
from fact.core.task_mirror_models import MirroredTask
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
    chat_key,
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
    task_row,
)
from run_start_env import finish
from scheduler_env import connect_runner
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from task_repo import PROJECT


async def test_chat_opens_empty_and_its_first_message_starts_one_session_per_gate_for_its_project(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, _ = await gated(app)
    empty = (await client.get(chat_url(run_id))).json()  # the page opens before any run: nothing started
    assert (empty["run_id"], empty["question"], temporal.started) == (None, ASKED, [])

    opened = await start_chat(client, run_id)

    assert opened.status_code == HTTPStatus.CREATED, opened.text
    chat = opened.json()
    assert chat["key"] == f"fact:{PROJECT}/gate-{run_id}.{GATE}"
    workflow_type, spec = temporal.started[-1]
    assert (workflow_type, spec.project, spec.built_in) == ("chat", PROJECT, False)  # `workflows.chat`, as any chat's
    assert (spec.runner_pool, temporal.queues[-1]) == (f"{PROJECT}/local", workflow_queue(PROJECT))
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
        started = await session.get(Run, chat["run"]["run_id"])
        acme = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert started is not None
        assert (started.project_id, started.built_in) == (acme, False)  # its cost is the project's

    again = await start_chat(
        client, run_id, "And the token's scope?"
    )  # its run is open: the message goes to its session

    assert again.status_code == HTTPStatus.CONFLICT
    assert len(temporal.started) == 1
    read = (await client.get(chat_url(run_id))).json()
    assert (read["run_id"], read["gate_open"], read["question"]) == (chat["run"]["run_id"], True, ASKED)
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

    await start_chat(client, run_id)

    opened = (await client.get(chat_url(run_id))).json()
    assert (opened["approve_label"], opened["decline_label"]) == ("Deploy", "Don't deploy")
    assert "Its two buttons: `Deploy` (`approve`)" in temporal.started[-1][1].opening_context


async def test_opening_a_gates_chat_prepares_its_session_once_and_the_first_message_takes_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, _ = await gated(app)
    await connect_runner(app.state)

    for _ in range(2):  # the page opened twice, or in two tabs: one session
        asked = await client.post(f"/api/v1/projects/{PROJECT}/chat/prepare", json={"task_key": chat_key(run_id)})
        assert asked.status_code == HTTPStatus.OK, asked.text
        assert asked.json()["prepared"]

    ((workflow_type, prepared),) = temporal.started
    assert workflow_type == PREPARE_WORKFLOW
    assert prepared.workflow == "chat"
    (branch,) = {repo.branch for repo in prepared.run.repos}
    assert branch.startswith(PLANNING_PREFIX)  # as its run's
    assert (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json() == []  # no chat before its message
    started = (await start_chat(client, run_id)).json()
    assert started["run"]["run_id"] == prepared.run.run_id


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


async def test_an_old_gate_chat_still_opens_and_its_next_message_goes_on_in_the_projects_chat(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    run_id, _ = await gated(app)
    chat = (await start_chat(client, run_id)).json()
    async with app.state.sessions() as session, session.begin():  # as fact ran it before, on a workflow of its own
        old = await session.get_one(Run, chat["run"]["run_id"])
        old.workflow_type, old.built_in = "gate_chat", True
    await finish(client, chat["run"]["run_id"], "stopped")

    read = (await client.get(chat_url(run_id))).json()
    listed = (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json()

    assert (read["run_id"], read["running"]) == (chat["run"]["run_id"], False)
    assert [(each["key"], each["workflow"]) for each in listed] == [(chat["key"], "gate")]
    assert (await start_chat(client, run_id, "And now?")).status_code == HTTPStatus.CREATED
    assert temporal.started[-1][0] == "chat"


async def test_the_loser_of_two_simultaneous_starts_goes_on_with_the_winners_chat(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, _ = await gated(app)
    create = gate_chats.create_internal_task

    async def _beaten(session: AsyncSession, *args: Any, **kwargs: Any) -> MirroredTask:  # noqa: ANN401
        async with app.state.sessions() as winner:
            await create(winner, *args, **kwargs)
        return await create(session, *args, **kwargs)

    monkeypatch.setattr(gate_chats, "create_internal_task", _beaten)

    opened = await start_chat(client, run_id)

    assert opened.status_code == HTTPStatus.CREATED, opened.text
    assert opened.json()["key"] == chat_key(run_id)
    assert ASKED in temporal.started[-1][1].opening_context
