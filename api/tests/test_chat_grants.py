"""What allowing one request, or everything, does to the chat's requests already open (`fact.api.chat_grants`)."""

from collections.abc import AsyncIterator
from http import HTTPStatus

import pytest
from chat_env import CHAT, LABELS, STOP, TASK, Chat, open_chat
from fact.api.auth.chat_gate import RUNS_FREE
from fact.core.chat_request_models import ChatRequest
from fact.core.enums import RunOutcome
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

PAUSE = "/api/v1/projects/fact/pause"
SYNC = "/api/v1/projects/fact/catch-up"
START = {"project": "fact", "task_key": TASK}


@pytest.fixture
async def chat(app: FastAPI) -> AsyncIterator[Chat]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield await open_chat(app, http)


async def _open(chat: Chat) -> set[str]:
    return {each["id"] for each in (await chat.shown())["asks"]}


async def _heard(chat: Chat, request_id: str) -> str:
    answer = await chat.act("GET", f"/api/v1/runs/{CHAT}/chat/requests/{request_id}/answer?wait=0")
    return answer.json()["state"]


async def test_an_easy_action_allowed_in_the_chat_allows_its_other_open_requests(chat: Chat) -> None:
    first = await chat.asks("PATCH", LABELS, {"priority": "high"})
    second = await chat.asks("PATCH", LABELS, {"priority": "low"})
    ready = await chat.asks("PATCH", LABELS, {"ready": True})  # the same route, with consequences
    sync = await chat.asks("POST", SYNC)  # another action
    bobs = await chat.asks("PATCH", LABELS, {"priority": "low"}, who="bob")
    await chat.answer(first, allow=True)
    assert await _open(chat) == {ready, sync, bobs}
    assert await _heard(chat, second) == "allowed"
    repeated = await chat.act("PATCH", LABELS, {"priority": "low"})
    assert repeated.status_code != HTTPStatus.PRECONDITION_REQUIRED


async def test_allow_all_allows_the_open_requests_it_covers(chat: Chat) -> None:
    stop = await chat.asks("POST", STOP, {})
    pause = await chat.asks("POST", PAUSE)
    other = await chat.asks("GET", "/api/v1/projects/remote")
    bobs = await chat.asks("POST", STOP, {}, who="bob")
    await chat.allow_all()
    assert await _open(chat) == {pause, other, bobs}
    assert await _heard(chat, stop) == "allowed"
    assert (await chat.act("POST", STOP, {})).status_code == HTTPStatus.ACCEPTED
    acts = {each["id"]: each["allowed_by"] for each in (await chat.shown())["acts"]}
    assert acts == {stop: "allow_all"}


async def test_allow_all_leaves_the_open_starts_past_the_free_ones_asking(chat: Chat) -> None:
    async with chat.app.state.sessions() as session, session.begin():
        project_id = (await session.get_one(Run, CHAT)).project_id
        made = {"project_id": project_id, "about_id": project_id, "chat_run_id": CHAT, "run_id": CHAT}
        texts = {"level": "consequences", "route": "POST /api/v1/runs", "call": {}, "words": {"ask": "a", "done": "b"}}
        for n in range(RUNS_FREE - 1):
            row = ChatRequest(**made, **texts, call_hash=str(n), user_id=chat.people["ada"], state="done")
            row.starts_run, row.created_at = True, utcnow()
            session.add(row)
    tenth = await chat.asks("POST", "/api/v1/runs", START)
    eleventh = await chat.asks("POST", "/api/v1/runs", {**START, "instructions": "again"})
    await chat.allow_all()
    assert await _open(chat) == {eleventh}
    assert await _heard(chat, tenth) == "allowed"
    await chat.asks("POST", "/api/v1/runs", {**START, "instructions": "more"})  # the tenth, allowed, is counted


async def test_in_a_draft_one_next_run_is_told_everything_allowed(chat: Chat, monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []

    async def go_on(_start: object, _key: str, message: object) -> None:
        said.append(message.text)  # ty: ignore[unresolved-attribute] - a `Said`

    monkeypatch.setattr("fact.api.chat_answered.ChatStart.go_on", go_on)
    easy = [await chat.asks("PATCH", LABELS, {"priority": each}) for each in ("high", "low")]
    await chat.asks("POST", STOP, {})
    pause = await chat.asks("POST", PAUSE)
    await chat.ends(RunOutcome.STOPPED)
    await chat.answer(easy[0], allow=True)
    await chat.allow_all()
    await chat.allow_all()  # nothing it covers is left: no other run
    assert [text.count("I allowed this") for text in said] == [2, 1]
    assert await _open(chat) == {pause}
    async with chat.app.state.sessions() as session:
        rows = [await session.get_one(ChatRequest, each) for each in easy]
    assert all(row.told_at is not None for row in rows)
