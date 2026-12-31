"""The cards of fact in front (`docs/spec/notifications.md`, While fact is in front): which chats, in which browser."""

# ruff: noqa: F811 - fixtures imported from push_env by name

import pytest
from fact.api.chat_states import reply_state
from fact.core.gates import SessionPhase, SessionState, SessionStatus, WorkflowStatus
from fastapi import FastAPI
from httpx import AsyncClient
from push_env import (  # noqa: F401 - fixtures
    PushService,
    ada,
    app,
    browser_id,
    say,
    service,
    settings,
    signed_in,
    start_chat,
    turn_on,
    use,
)
from task_repo import PROJECT


async def _cards(client: AsyncClient, browser: str) -> dict[str, bool]:
    ready = await client.get("/api/v1/account/ready-chats", params={"browser": browser_id(browser)})
    assert ready.is_success, ready.text
    return {chat["title"]: chat["card"] for chat in ready.json()}


async def test_a_reply_is_a_card_in_the_browser_in_use_alone_and_no_push(
    app: FastAPI, client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    run_id, _ = await start_chat(client)
    await use(ada, "phone", used_s_ago=60)
    await use(ada, "desk")  # which notifies nobody: no device is turned on yet
    await say(client, run_id, "m2")
    assert await _cards(ada, "desk") == {"Export runs": True}
    assert await _cards(ada, "phone") == {"Export runs": False}
    await turn_on(service, ada, "phone")
    await say(client, run_id, "m3")
    assert service.take() == []

    await use(ada, "desk", run_id)  # the chat is in view
    assert await _cards(ada, "desk") == {"Export runs": False}
    await use(ada, "desk", used_s_ago=600)  # nobody is there: her phone is notified instead
    assert await _cards(ada, "desk") == {"Export runs": False}
    async with await signed_in(app, "grace", {PROJECT: "member"}) as grace:  # she wrote in no chat
        await use(grace, "hers")
        assert await _cards(grace, "hers") == {}


async def test_a_reply_is_a_card_in_the_browser_still_in_use_once_the_last_used_one_is_left(
    client: AsyncClient, ada: AsyncClient, service: PushService
) -> None:
    await turn_on(service, ada, "phone")
    run_id, _ = await start_chat(client)
    phone_view = "/api/v1/account/views/tab-00000002"
    await use(ada, "desk", used_s_ago=20)
    await use(ada, "phone", view=phone_view)
    await say(client, run_id, "m2")
    assert (await _cards(ada, "desk"), await _cards(ada, "phone")) == ({"Export runs": False}, {"Export runs": True})
    await ada.delete(phone_view)  # a glance, then the phone is locked
    await say(client, run_id, "m3")
    assert await _cards(ada, "desk") == {"Export runs": True}
    assert service.take() == []


PLAN, RESULTS = "fact:acme/plan-1", "fact:acme/results-experiment.tone.1"
FACT_CHANGE = {"fact_pr": {"title": "chore: x", "body": "y"}}
FACT_AND_TASK = {**FACT_CHANGE, "create": [{"ref": "a", "title": "feat: x"}]}
REPLYING = {"state": SessionState.THINKING, "phase": SessionPhase.ANSWERING}


@pytest.mark.parametrize(
    ("key", "live", "state"),
    [
        (PLAN, REPLYING, "your_turn"),
        (PLAN, {**REPLYING, "plan_complete": True}, "ready_to_commit"),  # its save has not ended yet
        (PLAN, {"state": SessionState.WAITING, "saving": True, "plan_complete": True}, "ready_to_commit"),
        (PLAN, {**REPLYING, "plan_complete": True, "output": FACT_CHANGE}, "your_turn"),  # its check has not passed yet
        (PLAN, {"state": SessionState.WAITING, "can_commit": True, "output": FACT_CHANGE}, "ready_for_pr"),
        (PLAN, {"state": SessionState.WAITING, "can_commit": True, "output": FACT_AND_TASK}, "ready_to_commit"),
        (PLAN, {"state": SessionState.WAITING, "plan_complete": True}, "your_turn"),  # the commit is refused
        (RESULTS, {"state": SessionState.WAITING, "can_commit": True}, "ready_for_pr"),
        (PLAN, {"state": SessionState.THINKING, "phase": SessionPhase.STARTING_AGENT}, None),  # the agent's own turn
        (PLAN, {"state": SessionState.COMMITTING}, None),
        (PLAN, {"state": SessionState.COMMITTING, "commit_error": "refused"}, "your_turn"),
        (PLAN, {"state": SessionState.STOPPING}, None),
    ],
)
def test_a_reply_asks_what_its_session_is_left_in(key: str, live: dict, state: str | None) -> None:
    session = SessionStatus(stage_id="plan", **live)
    assert reply_state(key, WorkflowStatus(session=session)) == state
