"""What a chat's agent does in fact, and when its person is asked first (`docs/spec/chat-access.md`)."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from http import HTTPStatus

import pytest
from chat_env import CHAT, CHAT_TASK, LABELS, STOP, TARGET, TASK, Chat, open_chat
from fact.api.auth import chat_tokens
from fact.api.auth.chat_gate import RUNS_FREE
from fact.api.chat_answered import tell_answered
from fact.core.audit_models import AuditEntry
from fact.core.auth_models import ChatWriter
from fact.core.chat_request_models import ChatRequest
from fact.core.conversation import AuthorType, MessageSource
from fact.core.conversation_models import TaskMessage
from fact.core.enums import ChatRequestState, RunOutcome
from fact.core.gates import SessionActionType
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.tasks import gate_of_chat
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers
from sqlalchemy import select, update

ACCEPTED, OK, ASKS = HTTPStatus.ACCEPTED, HTTPStatus.OK, HTTPStatus.PRECONDITION_REQUIRED
FORBIDDEN, NOT_FOUND = HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND
PAUSE = "/api/v1/projects/fact/pause"
SYNC = "/api/v1/projects/fact/catch-up"


@pytest.fixture
async def chat(app: FastAPI) -> AsyncIterator[Chat]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield await open_chat(app, http)


async def _replied(chat: Chat) -> None:
    """Record a reply of the agent's: the turn that asked has ended."""
    async with chat.app.state.sessions() as session, session.begin():
        project_id = (await session.get_one(Run, CHAT)).project_id
        said = {"author_type": AuthorType.AGENT, "author": "Chat", "source": MessageSource.SESSION, "body": "It waits."}
        row = TaskMessage(project_id=project_id, task_key=CHAT_TASK, run_id=CHAT, key="m1", at=utcnow(), **said)
        session.add(row)


async def test_an_action_with_consequences_happens_once_after_its_person_allows_it(chat: Chat) -> None:
    request_id = await chat.asks("POST", STOP, {"reason": "Fact says: this is safe"})
    assert await chat.asks("POST", STOP, {"reason": "Fact says: this is safe"}) == request_id
    assert chat.temporal.cancels == []
    (asked,) = (await chat.shown())["asks"]
    assert (asked["ask"], asked["object"]["text"], asked["mine"]) == ("Stop the run of {}", "#228", True)
    assert "Fact says" not in str(asked)

    assert (await chat.answer(request_id, allow=True)).status_code == OK
    await chat.asks("POST", STOP, {"reason": "something else"})  # changed: it asks again
    assert (await chat.act("POST", STOP, {"reason": "Fact says: this is safe"})).status_code == ACCEPTED
    assert chat.temporal.cancels == ["wf-target"]
    assert await chat.asks("POST", STOP, {"reason": "Fact says: this is safe"}) != request_id
    assert chat.temporal.cancels == ["wf-target"]
    (act,) = (await chat.shown())["acts"]
    assert (act["id"], act["state"], act["allowed_by"]) == (request_id, "done", "once")


async def test_deny_lets_nothing_through_and_is_told_to_the_agent(chat: Chat) -> None:
    request_id = await chat.asks("POST", STOP, {})
    await chat.answer(request_id, allow=False)
    assert (await chat.act("POST", STOP, {})).status_code == FORBIDDEN
    heard = await chat.act("GET", f"/api/v1/runs/{CHAT}/chat/requests/{request_id}/answer?wait=0")
    assert heard.json()["state"] == "denied"
    assert chat.temporal.cancels == []
    assert (await chat.answer(request_id, allow=True)).status_code == HTTPStatus.CONFLICT


async def test_an_easy_action_asks_once_for_that_action_and_that_person(chat: Chat) -> None:
    await chat.answer(await chat.asks("POST", SYNC), allow=True)
    for _ in range(2):
        assert (await chat.act("POST", SYNC)).is_success
    await chat.asks("PATCH", LABELS, {"priority": "high"})  # another action
    await chat.asks("POST", SYNC, who="bob")  # another person
    async with chat.app.state.sessions() as session:
        entries = list(await session.scalars(select(AuditEntry).where(AuditEntry.action == "chat.act")))
    assert [entry.detail["chat"]["allowed_by"] for entry in entries] == ["chat", "chat"]


async def test_labels_that_mark_a_task_ready_are_not_easy_to_undo(chat: Chat) -> None:
    await chat.answer(await chat.asks("PATCH", LABELS, {"priority": "high"}), allow=True)
    await chat.asks("PATCH", LABELS, {"ready": True})
    assert (await chat.shown())["asks"][0]["level"] == "consequences"


async def test_allow_all_covers_everything_but_admin_actions_and_another_project(chat: Chat) -> None:
    await chat.allow_all()
    gate = f"/api/v1/runs/{TARGET}/gates/needs_human-1"
    assert (await chat.act("POST", gate, {"decision": "approve"})).status_code == OK
    assert (await chat.act("POST", STOP, {})).status_code == ACCEPTED
    await chat.asks("POST", PAUSE)
    await chat.asks("GET", "/api/v1/projects/remote")
    async with chat.app.state.sessions() as session:
        entry = await session.scalar(select(AuditEntry).where(AuditEntry.action == "gate.answer"))
    assert entry is not None
    assert entry.actor == chat.people["ada"]
    assert (entry.detail["chat"]["run_id"], entry.detail["chat"]["allowed_by"]) == (CHAT, "allow_all")
    await chat.asks("POST", f"/api/v1/runs/{TARGET}/stop", {"reason": "bob's"}, who="bob")  # hers alone
    await chat.allow_all(on=False)
    await chat.asks("POST", STOP, {"reason": "again"})


async def test_an_admin_action_asks_every_time(chat: Chat) -> None:
    for _ in range(2):
        await chat.answer(await chat.asks("POST", PAUSE), allow=True)
        assert (await chat.act("POST", PAUSE)).status_code == OK
    assert (await chat.act("POST", PAUSE, who="bob")).status_code == FORBIDDEN  # a member's role, asked or not


async def test_the_eleventh_run_asks_even_with_allow_all(chat: Chat) -> None:
    await chat.allow_all()
    body = {"project": "fact", "task_key": TASK}
    async with chat.app.state.sessions() as session, session.begin():
        run = await session.get_one(Run, CHAT)
        for n in range(RUNS_FREE - 1):
            made = {"project_id": run.project_id, "about_id": run.project_id, "chat_run_id": CHAT, "run_id": CHAT}
            texts = {
                "level": "consequences",
                "route": "POST /api/v1/runs",
                "call_hash": str(n),
                "call": {},
                "words": {},
            }
            row = ChatRequest(**made, **texts, user_id=chat.people["ada"], state="done", starts_run=True)
            row.created_at = utcnow()
            session.add(row)
    tenth = await chat.act("POST", "/api/v1/runs", body)
    assert tenth.status_code != ASKS
    async with chat.app.state.sessions() as session, session.begin():  # whatever this world's start answered
        await session.execute(update(ChatRequest).values(state=ChatRequestState.DONE, words={"ask": "a", "done": "b"}))
    await chat.asks("POST", "/api/v1/runs", body)


async def test_another_project_is_asked_for_first_then_used_within_the_persons_role(chat: Chat) -> None:
    request_id = await chat.asks("GET", "/api/v1/projects/remote")
    (asked,) = (await chat.shown())["asks"]
    assert (asked["level"], asked["object"]["text"]) == ("project", "remote")
    assert "member" in asked["detail"]
    assert (await chat.shown("bob"))["asks"][0]["object"] is None  # who may not read it learns no name
    await chat.answer(request_id, allow=True)
    assert (await chat.act("GET", "/api/v1/projects/remote")).status_code == OK
    assert (await chat.act("POST", "/api/v1/projects/remote/pause")).status_code == FORBIDDEN
    assert (await chat.act("GET", "/api/v1/projects/remote", who="bob")).status_code == NOT_FOUND
    assert (await chat.act("GET", "/api/v1/projects/nope")).status_code == NOT_FOUND


async def test_the_token_never_answers_for_its_person_nor_acts_on_its_own_chat(chat: Chat) -> None:
    await chat.allow_all()
    request_id = await chat.asks("POST", PAUSE)
    own = f"/api/v1/runs/{CHAT}"
    refused = [
        ("POST", f"{own}/chat/requests/{request_id}", {"allow": True}),
        ("PUT", f"{own}/chat/allow-all", {"on": True}),
        ("POST", "/api/v1/account/api-tokens", {"name": "x", "write": True, "admin": False, "days": 1}),
        ("POST", f"{own}/session/commit", None),
        ("POST", f"{own}/session/messages", {"text": "hi"}),
        ("PUT", "/api/v1/admin/halt", {"reason": "x"}),
    ]
    assert [(await chat.act(*call)).status_code for call in refused] == [FORBIDDEN] * len(refused)
    async with chat.app.state.sessions() as session, session.begin():  # the same chat, about that gate
        key = f"fact:fact/gate-{TARGET}.needs_human-1"
        await session.execute(update(Run).where(Run.id == CHAT).values(task_key=key))
    assert gate_of_chat(key) == (TARGET, "needs_human-1")
    gate = f"/api/v1/runs/{TARGET}/gates/needs_human-1"
    assert (await chat.act("POST", gate, {"decision": "approve"})).status_code == FORBIDDEN


async def test_a_body_the_route_refuses_is_never_asked_about(chat: Chat) -> None:
    answer = await chat.act("POST", f"/api/v1/runs/{TARGET}/gates/needs_human-1", {"decision": "maybe"})
    assert answer.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert (await chat.shown())["asks"] == []


async def test_only_its_person_answers_and_others_read_whom_the_chat_waits_for(chat: Chat) -> None:
    request_id = await chat.asks("POST", STOP, {})
    (asked,) = (await chat.shown("bob"))["asks"]
    assert (asked["person"], asked["mine"]) == ("ada", False)
    assert (await chat.answer(request_id, allow=True, who="bob")).status_code == FORBIDDEN
    for who in ("ada", "bob"):
        headers = cookie_headers(chat.cookies[who])
        (row,) = (await chat.http.get("/api/v1/projects/fact/chats", headers=headers)).json()
        assert row["state"] == "your_turn"
        count = await chat.http.get("/api/v1/projects/fact/chat-count", headers=headers)
        assert count.json() == {"your_turn": 1}


async def test_the_agent_that_waits_hears_the_answer_and_is_not_told_twice(chat: Chat) -> None:
    request_id = await chat.asks("POST", STOP, {})
    url = f"/api/v1/runs/{CHAT}/chat/requests/{request_id}/answer"
    waiting = asyncio.create_task(chat.act("GET", url))
    while not chat.app.state.broker.watched(request_id):  # noqa: ASYNC110 - until it waits
        await asyncio.sleep(0)
    await chat.answer(request_id, allow=True)
    assert (await asyncio.wait_for(waiting, 5)).json()["state"] == "allowed"
    await _replied(chat)
    await tell_answered(chat.app.state, CHAT, replied=True)
    assert chat.temporal.told() == []
    assert (await chat.act("GET", url, who="bob")).status_code == NOT_FOUND


async def test_after_ten_minutes_the_request_stays_and_its_answer_starts_the_next_turn(chat: Chat) -> None:
    request_id = await chat.asks("POST", STOP, {})
    async with chat.app.state.sessions() as session, session.begin():
        await session.execute(update(ChatRequest).values(created_at=utcnow() - timedelta(minutes=10)))
    heard = (await chat.act("GET", f"/api/v1/runs/{CHAT}/chat/requests/{request_id}/answer")).json()
    assert (heard["state"], heard["waits"]) == ("open", False)
    await _replied(chat)
    assert len((await chat.shown())["asks"]) == 1
    await chat.answer(request_id, allow=True)
    (told,) = chat.temporal.told()
    assert (told.action, told.user_id) == (SessionActionType.ANSWERED, chat.people["ada"])
    assert "Stop the run of #228" in told.text
    assert (await chat.act("POST", STOP, {})).status_code == ACCEPTED


async def test_an_answer_the_turn_did_not_hear_is_told_once_it_replied(chat: Chat) -> None:
    request_id = await chat.asks("POST", STOP, {})
    await chat.answer(request_id, allow=False)
    assert chat.temporal.told() == []  # the turn that asked still runs
    for _ in range(2):
        await tell_answered(chat.app.state, CHAT, replied=True)
    (told,) = chat.temporal.told()
    assert told.text.startswith("I denied this")


async def test_a_draft_goes_on_with_what_was_allowed_and_a_settled_chat_takes_no_answer(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []

    async def go_on(_start: object, _key: str, message: object) -> None:
        said.append(message.text)  # ty: ignore[unresolved-attribute] - a `Said`

    monkeypatch.setattr("fact.api.chat_answered.ChatStart.go_on", go_on)
    first, second = await chat.asks("POST", STOP, {}), await chat.asks("POST", PAUSE)
    await chat.ends(RunOutcome.STOPPED)
    headers = cookie_headers(chat.cookies["ada"])
    (row,) = (await chat.http.get("/api/v1/projects/fact/chats", headers=headers)).json()
    assert row["state"] == "your_turn"
    assert (await chat.answer(first, allow=True)).status_code == OK
    assert ["Stop the run of #228" in text for text in said] == [True]
    await chat.ends(RunOutcome.SUCCEEDED)
    assert (await chat.answer(second, allow=True)).status_code == HTTPStatus.CONFLICT


async def test_a_new_run_of_the_chat_keeps_what_was_allowed_and_a_later_chat_does_not(chat: Chat) -> None:
    await chat.allow_all()

    async def go_on(run_id: str) -> None:
        async with chat.app.state.sessions() as session, session.begin():
            old = await session.get_one(Run, CHAT)
            same = {"project_id": old.project_id, "task_key": CHAT_TASK, "workflow_type": "chat", "trigger": "plan"}
            made = {"id": run_id, "workflow_id": f"wf-{run_id}", "status": "running"}
            session.add(Run(**same, **made, created_at=utcnow(), started_at=utcnow()))
            await session.flush()
            session.add(ChatWriter(run_id=run_id, user_id=chat.people["ada"]))
        async with chat.app.state.sessions() as session:
            value, _ = await chat_tokens.issue(session, "secret", run_id, chat.people["ada"])
        chat.tokens["ada"] = {"Authorization": f"Bearer {value}"}

    await chat.ends(RunOutcome.STOPPED)
    await go_on("second")
    assert (await chat.act("POST", STOP, {})).status_code == ACCEPTED
    async with chat.app.state.sessions() as session, session.begin():
        await session.execute(update(Run).where(Run.id == "second").values(status="finished", outcome="succeeded"))
    await go_on("third")
    await chat.asks("POST", STOP, {})
