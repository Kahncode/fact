"""
A chat that changes `.fact/`, which AI edit's buttons start (`docs/spec/ui-chats.md`, AI edit): an ordinary new chat.

It runs the project's own chat workflow for whoever writes in the project, several at once, also while the newest
`.fact/` has a file that does not read, since the chat is how a person has it fixed. An AI edit of when it had a
workflow of its own still reads.
"""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from chat_history_env import add_session, add_task
from fact.core.models import Project, Run
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from planning_env import FakeTemporal, new_task, plan, planner_settings, planning_app
from scheduler_env import connect_runner
from sqlalchemy import update
from task_repo import PROJECT

POOL = f"{PROJECT}/local"
MESSAGE = "What is out of date in `.fact/`?"
OLD_KEY = f"fact:{PROJECT}/edit-1"
PR = {"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12", "head_sha": "abc"}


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
        await connect_runner(application.state, POOL)
        yield application


async def test_a_second_chat_starts_while_the_first_is_open_each_on_a_branch_of_its_own(
    client: AsyncClient, temporal: FakeTemporal
) -> None:
    first, second = await new_task(client, MESSAGE), await new_task(client, MESSAGE)

    assert first["key"] != second["key"]
    started = temporal.started[-2:]
    assert [(name, spec.built_in, spec.task.body) for name, spec in started] == [("chat", False, MESSAGE)] * 2
    # its PR is its branch's, so each has its own
    assert not {r.branch for r in started[0][1].repos} & {r.branch for r in started[1][1].repos}


@pytest.mark.parametrize(("role", "status"), [("member", HTTPStatus.CREATED), ("viewer", HTTPStatus.FORBIDDEN)])
async def test_whoever_writes_in_the_project_starts_one_and_a_viewer_does_not(
    app: FastAPI, temporal: FakeTemporal, role: str, status: HTTPStatus
) -> None:
    async with app.state.sessions() as session, session.begin():  # roles count outside the factory's own organization
        await session.execute(update(Project).where(Project.name == PROJECT).values(internal=False))
    headers = cookie_headers(await person(app, "ada", {PROJECT: role}), "http://test")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as ada:
        answer = await ada.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": MESSAGE})

    assert answer.status_code == status, answer.text
    assert len(temporal.started) == (1 if status == HTTPStatus.CREATED else 0)


async def test_one_starts_though_a_workflow_file_of_the_newest_fact_does_not_read(
    client: AsyncClient, temporal: FakeTemporal, checkout: Path
) -> None:
    workflows = checkout / ".fact" / "workflows"
    workflows.mkdir(exist_ok=True)
    (workflows / "standard.yaml").write_text("unknown_key: 1\n", encoding="utf-8")

    await new_task(client, "Fix this error.")

    assert temporal.started[-1][0] == "chat"


async def test_one_starts_on_a_pool_paused_by_a_workflow_code_error(
    client: AsyncClient, temporal: FakeTemporal
) -> None:
    """Fix with AI: the pause holds the project's tasks, never the chat that fixes its cause."""
    body = {"workflow_id": "wf-1", "project": PROJECT, "task_key": "gh:acme/app#4", "workflow_type": "standard"}
    failed = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    error = {"reason": "TypeError: level", "file": ".fact/workflows/standard.py", "line": 41}
    paused = await client.post(f"/api/v1/runs/{failed}/runner-configuration-error", json=error)
    assert paused.json()["pool"] == POOL

    started = await new_task(client, "Fix this error.")

    _, spec = temporal.started[-1]
    assert (spec.runner_pool, spec.starts_without_slot) == (POOL, False)
    assert (await client.get(f"/api/v1/runs/{started['run']['run_id']}")).json()["paused"] is None


async def test_an_ai_edit_of_the_old_built_in_still_opens_and_a_message_goes_on_in_a_new_chat(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await add_task(app, OLD_KEY, title="Edit .fact/ of acme", body="Move the range")
    said = (("agent", "I moved it."),)
    await add_session(app, "old", OLD_KEY, 5, outputs={"change_set": ("merged", {"prs": [PR]})}, said=said)
    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Run).where(Run.id == "old").values(built_in=True, workflow_type="edit"))

    run = (await client.get("/api/v1/runs/old")).json()
    assert (run["workflow_type"], run["prs"][0]["state"]) == ("edit", "merged")
    messages = (await client.get("/api/v1/runs/old/conversation")).json()
    assert [message["body"] for message in messages] == ["I moved it."]
    task = (await client.get(f"/api/v1/projects/{PROJECT}/tasks/{OLD_KEY}")).json()
    assert (task["body"], [each["id"] for each in task["runs"]]) == ("Move the range", ["old"])
    [ended] = (await client.get("/api/v1/chat-history")).json()["chats"]
    assert (ended["key"], ended["workflow"], ended["outcome"]) == (OLD_KEY, "edit", "pr_merged")

    again = await plan(client, OLD_KEY, "And the prompts?")

    assert again.json()["key"] == f"fact:{PROJECT}/plan-1"
    assert "I moved it." in temporal.started[-1][1].task.body
