"""Chats' History: every chat that ended, newest ended first, with how it did, a page at a time and by its readers."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from chat_history_env import ANSWERED, DISCARDED, add_session, add_task, planned
from fact.core.conversation_models import TaskMessage
from fact.core.models import Project
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from planning_env import FakeTemporal, planner_settings, planning_app
from sqlalchemy import select
from task_repo import PROJECT

CHATS = f"/api/v1/projects/{PROJECT}/chats"
HISTORY = f"/api/v1/projects/{PROJECT}/chat-history"
ISSUE = "gh:acme/tasks#40"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, FakeTemporal()) as application:
        yield application


async def _history(client: AsyncClient, path: str = HISTORY, **params: str | int) -> list[dict[str, Any]]:
    answered = await client.get(path, params=params)
    assert answered.status_code == HTTPStatus.OK, answered.text
    return answered.json()["chats"]


def _merged(state: str) -> dict[str, tuple[str | None, dict[str, Any]]]:
    return {"change_set": (state, {"prs": []})}


@pytest.mark.parametrize(
    ("key", "ended", "outputs", "says"),
    [
        (f"fact:{PROJECT}/plan-1", "succeeded", planned("gh:a/b#1", "gh:a/b#2", edited=("gh:a/b#3",)), ("planned", 2)),
        (f"fact:{PROJECT}/plan-1", "succeeded", planned(edited=("gh:a/b#3",)), ("updated", 1)),
        (f"fact:{PROJECT}/plan-1", "succeeded", {}, ("committed", None)),
        (f"fact:{PROJECT}/plan-1", "succeeded", _merged("merged"), ("pr_merged", None)),
        (f"fact:{PROJECT}/plan-1", "succeeded", {**planned("gh:a/b#1"), **_merged("closed")}, ("planned", 1)),
        (f"fact:{PROJECT}/plan-1", "stopped", {}, ("closed", None)),
        (f"fact:{PROJECT}/gate-r1.needs_human-1", "stopped", ANSWERED, ("answered", None)),
        (ISSUE, "stopped", ANSWERED, ("answered", None)),
        (f"fact:{PROJECT}/edit-1", "succeeded", _merged("merged"), ("pr_merged", None)),
        (f"fact:{PROJECT}/edit-1", "succeeded", _merged("closed"), ("pr_closed", None)),
        (
            f"fact:{PROJECT}/results-comparison.3.1",
            "stopped",
            {**ANSWERED, "ending": ("run_more", {"name": "run_more", "runs": 4})},
            ("runs_started", None),
        ),
        (f"fact:{PROJECT}/results-comparison.3.1", "succeeded", _merged("merged"), ("pr_merged", None)),
    ],
)
async def test_a_settled_chat_is_in_history_with_how_it_ended_and_not_in_the_list(  # noqa: PLR0913, PLR0917 - its end
    app: FastAPI, client: AsyncClient, key: str, ended: str, outputs: dict, says: tuple[str, int | None]
) -> None:
    await add_task(app, key, title="The chat", state="open" if key == ISSUE else "closed")
    await add_session(app, "r1", key, 5, ended, outputs=outputs, said=(("person", "Hello"), ("agent", "Done.")))

    [chat] = await _history(client)

    assert (chat["key"], chat["title"], chat["run_id"]) == (key, "The chat", "r1")
    assert (chat["outcome"], chat["count"]) == says
    assert (chat["last_message"], chat["passage"]) == ("Done.", None)
    assert (await client.get(CHATS)).json() == []


async def test_open_drafted_in_review_and_discarded_chats_are_not_in_history(app: FastAPI, client: AsyncClient) -> None:
    kept = {"open": None, "draft": "stopped"}
    for n, (name, ended) in enumerate(kept.items()):
        await add_task(app, f"fact:{PROJECT}/plan-{n}1", state="open")
        await add_session(app, name, f"fact:{PROJECT}/plan-{n}1", 5, ended)
    await add_task(app, f"fact:{PROJECT}/edit-1", state="open")
    await add_session(app, "review", f"fact:{PROJECT}/edit-1", 5, outputs=_merged("open"))
    # a draft a message went on with, then discarded: Discard marks the last run alone
    await add_task(app, f"fact:{PROJECT}/plan-9")
    await add_session(app, "drafted", f"fact:{PROJECT}/plan-9", 5, "stopped")
    await add_session(app, "thrown", f"fact:{PROJECT}/plan-9", 6, "stopped", outputs=DISCARDED)

    assert await _history(client) == []
    assert {chat["run_id"] for chat in (await client.get(CHATS)).json()} == {"open", "draft", "review"}


async def test_a_task_is_one_row_by_its_newest_chat_kept_whatever_ran_since(app: FastAPI, client: AsyncClient) -> None:
    await add_task(app, ISSUE, state="open")
    await add_session(app, "first", ISSUE, 1, outputs=planned("gh:a/b#1"))
    await add_session(app, "second", ISSUE, 2, outputs=planned(edited=(ISSUE,)))
    await add_session(app, "work", ISSUE, 3, trigger="scheduler")
    await add_session(app, "discarded", ISSUE.upper().replace("GH:", "gh:"), 4, "stopped", outputs=DISCARDED)

    assert [(c["run_id"], c["outcome"]) for c in await _history(client)] == [("second", "updated")]

    await add_session(app, "resumed", ISSUE, 5, None)  # a chat is open on the task again

    assert await _history(client) == []


async def test_a_page_says_whether_more_follow_and_the_next_repeats_none(app: FastAPI, client: AsyncClient) -> None:
    for n in range(1, 6):
        await add_session(app, f"r{n}", f"fact:{PROJECT}/plan-{n}", n)

    first = (await client.get(HISTORY, params={"limit": 2})).json()
    await add_session(app, "late", f"fact:{PROJECT}/plan-6", 9)  # one more ends while the person scrolls
    second = (await client.get(HISTORY, params={"limit": 2, "after": first["chats"][-1]["run_id"]})).json()
    last = (await client.get(HISTORY, params={"limit": 2, "after": second["chats"][-1]["run_id"]})).json()

    pages = [([chat["run_id"] for chat in page["chats"]], page["more"]) for page in (first, second, last)]
    assert pages == [(["r5", "r4"], True), (["r3", "r2"], True), (["r1"], False)]


@pytest.mark.parametrize(
    ("q", "found", "passage"),
    [
        ("STATES queue", ["r1"], None),  # its title
        ("retry flaky", ["r1"], "Retry the flaky checks once"),  # the person's
        ("backoff QUEUE", ["r1"], "exponential backoff"),  # the agent's, with a word of the title
        ("jitter", ["r1"], "…jitter: full"),  # after an indent as long as what a passage shows before its word
        ("onboarding", ["r2"], "Rework the onboarding page"),  # the first message of a session task
        ("retry onboarding", [], None),  # no chat holds both
        ("100%", [], None),  # no wildcard
        ("up", ["r2"], None),  # two letters: titles alone, and `r1` says "up"
    ],
)
async def test_a_search_finds_every_word_in_the_title_or_the_messages(
    app: FastAPI, client: AsyncClient, q: str, found: list[str], passage: str | None
) -> None:
    long = "It waits. " * 40
    said = (
        ("person", "Retry the flaky checks once"),
        ("agent", f"{long}Up to exponential backoff, 1000. {long}\n{' ' * 34}jitter: full"),
    )
    await add_task(app, ISSUE, title="Rename the queue states", body="An issue about onboarding", state="open")
    await add_session(app, "r1", ISSUE, 1, said=said)
    await add_session(app, "impl", ISSUE, 2, said=(("agent", "Not a chat: onboarding"),), trigger="scheduler")
    await add_task(app, f"fact:{PROJECT}/plan-2", title="Setup", body="Rework the onboarding page")
    await add_session(app, "r2", f"fact:{PROJECT}/plan-2", 3, said=(("agent", "Which part?"),))

    chats = await _history(client, q=q)

    assert [chat["run_id"] for chat in chats] == found
    for chat in chats:
        assert (passage or "") in (chat["passage"] or "")
        assert (chat["passage"] is None) == (passage is None)
        assert len(chat["passage"] or "") <= 202  # noqa: PLR2004 - a row's few lines, and its two ellipses


async def test_history_is_given_to_the_lists_readers_alone_searched_or_not(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session, session.begin():
        acme = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert acme is not None
        acme.visibility, acme.internal = "private", False
        session.add(Project(name="other", home_repo="acme/other", status="active", visibility="private"))
    await add_session(app, "mine", f"fact:{PROJECT}/plan-1", 1, said=(("agent", "The secret plan"),))
    await add_session(app, "theirs", "fact:other/plan-1", 2, said=(("agent", "The secret plan"),), project="other")

    ada = cookie_headers(await person(app, "ada", {PROJECT: "member"}), "http://test")
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test", headers=ada) as member,
        AsyncClient(transport=transport, base_url="http://test") as visitor,
    ):
        for q in ("", "secret"):
            assert [c["run_id"] for c in await _history(client, "/api/v1/chat-history", q=q)] == ["theirs", "mine"]
            assert [c["run_id"] for c in await _history(member, "/api/v1/chat-history", q=q)] == ["mine"]
            assert [c["run_id"] for c in await _history(member, q=q)] == ["mine"]
            other = await member.get("/api/v1/projects/other/chat-history", params={"q": q})
            assert other.status_code == HTTPStatus.NOT_FOUND
        after = await member.get("/api/v1/chat-history", params={"after": "theirs"})
        assert after.status_code == HTTPStatus.NOT_FOUND
        assert (await visitor.get(HISTORY)).status_code == HTTPStatus.NOT_FOUND
        assert (await visitor.get("/api/v1/chat-history")).status_code == HTTPStatus.UNAUTHORIZED


async def test_a_chat_that_ended_on_a_message_of_files_alone_shows_their_names(
    app: FastAPI, client: AsyncClient
) -> None:
    key = f"fact:{PROJECT}/plan-1"
    await add_task(app, key, body="The first message")
    await add_session(app, "r1", key, 5, "stopped", said=(("person", ""),))
    async with app.state.sessions() as session, session.begin():
        message = await session.scalar(select(TaskMessage).where(TaskMessage.run_id == "r1"))
        message.files = [{"id": "a1", "name": "one.png"}, {"id": "a2", "name": "two.pdf"}]

    [chat] = await _history(client)

    assert chat["last_message"] == "one.png, two.pdf"
