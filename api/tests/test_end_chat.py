"""End chat: it ends a chat with nothing to write or send, open or a draft, keeps it in History, and refuses any other."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from chat_history_env import add_task
from fact.core.conversation_models import TaskMessage
from fact.core.gates import SessionStatus, WorkflowStatus
from fact.core.models import Run, Step
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from gate_chats_env import chat_key, gated
from httpx import AsyncClient, Response
from planning_env import (
    ISSUE,
    FakeGitHub,
    FakeTemporal,
    add_output,
    fake_github,
    plan,
    planner_settings,
    planning_app,
    task_row,
)
from results_chat_env import add_comparison, say
from run_start_env import finish
from sqlalchemy import func, select
from task_repo import PROJECT

CHATS = f"/api/v1/projects/{PROJECT}/chats"
HISTORY = f"/api/v1/projects/{PROJECT}/chat-history"
REPLY = "You need the App."
CHANGE = {"repo": "acme/home", "path": "docs/spec/app.md", "status": "M", "diff": ""}


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, acme_home, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        yield application


async def _end(client: AsyncClient, key: str) -> Response:
    return await client.post(f"/api/v1/projects/{PROJECT}/tasks/{key.replace('#', '%23')}/draft/end")


async def _start(app: FastAPI, client: AsyncClient, about: str) -> dict[str, Any]:
    """Start a chat `about` a new subject, a tracker task, a gate or some results; its agent answered once."""
    if about == "session":
        answer = await client.post(f"/api/v1/projects/{PROJECT}/planning-sessions", json={"message": "App or token?"})
    elif about == "task":
        await add_task(app, ISSUE, title="Choose how to sign in", state="open")
        answer = await plan(client, ISSUE, "App or token?")
    elif about == "gate":
        answer = await plan(client, chat_key((await gated(app))[0]), "App or token?")
    else:
        name = await add_comparison(app, [("default", "local"), ("other", "local")])
        answer = await say(client, "comparison", name, "App or token?")
    assert answer.status_code == HTTPStatus.CREATED, answer.text
    chat = answer.json()
    async with app.state.sessions() as session, session.begin():
        run = await session.get(Run, chat["run"]["run_id"])
        said = {"project_id": run.project_id, "task_key": run.task_key, "run_id": run.id, "source": "session"}
        session.add(TaskMessage(key="m1", author_type="agent", author="Plan", body=REPLY, at=datetime.now(UTC), **said))
    return chat


def _live(temporal: FakeTemporal, chat: dict[str, Any], **session: object) -> None:
    """Have the chat's session wait for the person, or be as `session` says."""
    status = SessionStatus.model_validate({"stage_id": "chat", "state": "waiting", **session})
    temporal.statuses[chat["run"]["workflow_id"]] = WorkflowStatus(session=status)


async def _stopped(client: AsyncClient, run_id: str) -> None:
    """Record the run's end, when the chat leaves the lists of those going on."""
    await finish(client, run_id, "stopped")
    ended = await client.patch(f"/api/v1/runs/{run_id}", json={"ended_at": "2026-11-01T01:00:00Z"})
    assert ended.status_code == HTTPStatus.OK, ended.text


async def _checkpoint(app: FastAPI, run_id: str, *changes: dict[str, str]) -> None:
    async with app.state.sessions() as session, session.begin():
        outputs = {"pushed": {}, "changes": list(changes)}
        before = select(func.count()).where(Step.run_id == run_id, Step.stage_id == "checkpoint")
        attempt = (await session.scalar(before)) + 1
        step = Step(run_id=run_id, stage_id="checkpoint", attempt=attempt, executor="shell", outputs=outputs)
        # the later the checkpoint the lower its id: a step's id is random and orders nothing
        step.id, step.status, step.outcome = f"{99 - attempt}-{run_id[:20]}", "finished", "passed"
        session.add(step)


@pytest.mark.parametrize("is_open", [True, False])
@pytest.mark.parametrize(
    ("about", "task"),
    [
        ("session", ("closed", "completed")),
        ("results", ("closed", "completed")),
        ("task", ("open", None)),
        ("gate", ("open", None)),
    ],
)
async def test_an_ended_chat_goes_to_history_and_a_message_goes_on_from_it(  # noqa: PLR0913, PLR0917 - its world
    app: FastAPI,
    client: AsyncClient,
    temporal: FakeTemporal,
    monkeypatch: pytest.MonkeyPatch,
    about: str,
    task: tuple[str, str | None],
    *,
    is_open: bool,
) -> None:
    chat = await _start(app, client, about)
    run_id, key = chat["run"]["run_id"], chat["key"]
    await add_output(app, run_id, "proposal", {"end_chat": True})
    _live(temporal, chat, output={"end_chat": True})
    if not is_open:
        await _stopped(client, run_id)
    started = len(temporal.started)
    with monkeypatch.context() as patched:
        github: FakeGitHub = fake_github(patched)  # for End chat alone: the starts read the issue as usual
        ended = await _end(client, key)

    assert ended.status_code == HTTPStatus.OK, ended.text
    assert temporal.cancelled == ([(chat["run"]["workflow_id"], "ended")] if is_open else [])
    assert len(temporal.started) == started
    assert github.deleted  # the work branch a checkpoint may have pushed
    assert (await task_row(app, key))[:2] == task
    if is_open:
        await _stopped(client, run_id)  # the cancelled run records its end
    assert (await client.get(CHATS)).json() == []
    assert [(c["key"], c["outcome"]) for c in (await client.get(HISTORY)).json()["chats"]] == [(key, "ended")]
    assert (await _end(client, key)).status_code == HTTPStatus.CONFLICT  # ended already

    followed = await plan(client, key, "And for two repositories?")

    assert followed.status_code == HTTPStatus.CREATED, followed.text
    assert (followed.json()["key"] == key) is (task[0] == "open")  # a closed chat goes on in a new one
    spec = temporal.started[-1][1]
    assert REPLY in f"{spec.opening_context}\n{spec.task.body}"
    assert "committed" not in f"{spec.opening_context}\n{spec.task.body}"


@pytest.mark.parametrize(
    "session", [{"state": "thinking"}, {"saving": True}, {"queued": {"text": "Go on", "at": "2027-01-01T00:00:00Z"}}]
)
async def test_end_chat_is_refused_while_the_agent_works(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, session: dict[str, object]
) -> None:
    chat = await _start(app, client, "session")
    _live(temporal, chat, **session)

    assert (await _end(client, chat["key"])).status_code == HTTPStatus.CONFLICT
    assert temporal.cancelled == []


@pytest.mark.parametrize("is_open", [True, False])
@pytest.mark.parametrize(
    "held",
    [
        {"create": [{"ref": "a", "title": "feat: a"}]},
        {"edit": [{"key": ISSUE}]},
        {"close": [{"key": ISSUE, "action": "drop", "reason": "No."}]},
        {"answer": {"action": "done"}},
        {"gate_answer": {"decision": "approve", "instructions": ""}},
        {"ending": {"name": "ship", "text": "Why."}},
        {"fact_pr": {"title": "fix(fact): a", "body": "b"}},
    ],
    ids=lambda held: next(iter(held)),
)
async def test_end_chat_is_refused_while_the_chat_proposes_something(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, held: dict[str, object], *, is_open: bool
) -> None:
    chat = await _start(app, client, "session")
    if is_open:
        _live(temporal, chat, output=held)
    else:
        await add_output(app, chat["run"]["run_id"], "proposal", held)
        await finish(client, chat["run"]["run_id"], "stopped")

    assert (await _end(client, chat["key"])).status_code == HTTPStatus.CONFLICT
    assert (await task_row(app, chat["key"]))[0] == "open"


@pytest.mark.parametrize("path", ["docs/spec/app.md", ".fact/project.yaml"])
async def test_end_chat_is_refused_while_the_work_branch_changes_a_file(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    chat = await _start(app, client, "session")
    await _checkpoint(app, chat["run"]["run_id"], CHANGE | {"path": path})
    await finish(client, chat["run"]["run_id"], "stopped")
    resumed = (await plan(client, chat["key"], "Why?")).json()  # its turns change nothing: no checkpoint of its own
    _live(temporal, resumed)
    fake_github(monkeypatch)
    run_id = resumed["run"]["run_id"]

    async def refused() -> None:
        answer = await _end(client, chat["key"])
        assert answer.status_code == HTTPStatus.CONFLICT
        assert path in answer.json()["detail"]
        assert (await client.get(f"/api/v1/runs/{run_id}")).json()["changed_file"] == path  # the page hides it

    await refused()
    await _checkpoint(app, run_id)  # the change undone
    await _checkpoint(app, run_id, CHANGE | {"path": path})  # and made again
    await refused()
    await _checkpoint(app, run_id)
    assert (await client.get(f"/api/v1/runs/{run_id}")).json()["changed_file"] is None
    ended = await _end(client, chat["key"])

    assert ended.status_code == HTTPStatus.OK, ended.text


async def test_a_file_an_earlier_chat_of_the_task_committed_is_no_change_of_this_one(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    committed = await _start(app, client, "task")
    await _checkpoint(app, committed["run"]["run_id"], CHANGE)
    await finish(client, committed["run"]["run_id"], "succeeded")
    _live(temporal, (await plan(client, ISSUE, "Why?")).json())
    fake_github(monkeypatch)

    ended = await _end(client, ISSUE)

    assert ended.status_code == HTTPStatus.OK, ended.text
