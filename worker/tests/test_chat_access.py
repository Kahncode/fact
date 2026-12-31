"""
A chat's access to fact (`docs/spec/chat-access.md`): each turn's token in its workspace, whose it is, and what is told.

The activities are those a runner registers, on the real API but for the token's route; the workflow has a stand-in.
"""

import asyncio
import gzip
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent_env import (
    DONE,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.activity_contract import AGENT_INTERRUPTED, AGENT_STEP, PLACE_CHAT_ACCESS, STORE_CHAT_FILES
from fact.core.artifacts import run_prefix
from fact.core.chat_access import CHAT_ACCESS_DIR, CURL_CONFIG, PlaceChatAccessInput
from fact.core.chat_file_inputs import StoreChatFilesInput
from fact.core.chat_files import CHAT_FILES_DIR
from fact.core.gates import SEND_MESSAGE, SessionAck, SessionAction, SessionActionType
from fact.core.harness_protocol import ToolDenial
from fact.core.settings import Settings
from fact.core.types import StepResult
from fact.sdk import harness as harness_value
from fact.sdk.chat_access import NO_ACCESS
from fact.worker.activity_workers import by_zone
from fact.worker.version_workers import factory_activities
from fastapi import FastAPI
from interactive_env import Turns, _waiting
from interactive_workflows import LightPlanning
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment
from test_interactive_early import StoppableTurns

# ruff: noqa: F811 - fixtures imported from agent_env by name

ADA, BOB, GONE = 1, 2, 3
FACTORY = "https://fact.example"
# without the shape betterleaks knows, so only what the runner holds can scrub them
TOKENS = {ADA: "adas-opaque-value-in-this-chat", BOB: "bobs-opaque-value-in-this-chat"}
UUID = "0b8f3f7e-9d5e-4a34-8c39-1f6c3b1f2a10"


class Api(httpx.AsyncBaseTransport):
    """The real API, but for `chat-token`: each person's token, and 403 for `GONE`."""

    def __init__(self, app: FastAPI) -> None:
        self._app = httpx.ASGITransport(app=app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/chat-token"):
            return await self._app.handle_async_request(request)
        token = TOKENS.get(json.loads(request.content)["user_id"])
        if token is None:
            return httpx.Response(HTTPStatus.FORBIDDEN, json={"detail": "refused"}, request=request)
        expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        return httpx.Response(HTTPStatus.OK, json={"token": token, "expires_at": expires}, request=request)


def _files(folder: Path) -> set[Path]:
    return {path for path in folder.rglob("*") if path.is_file()}


def _registered(settings: Settings, http: httpx.AsyncClient, env: Env) -> dict[str, Callable[..., Any]]:
    """Return the workspace activities a runner registers, by name."""
    activities = by_zone(factory_activities(settings, http, env.runner, None))["workspace"]
    return {getattr(each, "__temporal_activity_definition").name: each for each in activities}


async def test_each_turn_replaces_the_token_beside_the_clones_and_the_runner_scrubs_it(
    env: Env, client: httpx.AsyncClient, app: FastAPI, settings: Settings
) -> None:
    root, run_id = Path(env.handle.root), env.handle.run_id
    config = root / CHAT_ACCESS_DIR / CURL_CONFIG
    before = _files(root)
    async with httpx.AsyncClient(transport=Api(app), base_url="http://test", headers=client.headers) as http:
        named = _registered(settings, http, env)

        async def place(user_id: int | None) -> str:
            spec = PlaceChatAccessInput(run_id=run_id, handle=env.handle, user_id=user_id)
            await ActivityEnvironment().run(named[PLACE_CHAT_ACCESS], spec)
            return config.read_text(encoding="utf-8")

        for person in (ADA, BOB):
            assert await place(person) == f'header = "Authorization: Bearer {TOKENS[person]}"\n'
        assert _files(root) - before == {config}  # nothing in a clone
        for nobody in (GONE, None):  # never the person's before
            assert "Bearer" not in await place(nobody)

        shown = root / CHAT_FILES_DIR / "leak.txt"
        shown.parent.mkdir(exist_ok=True)
        shown.write_text(f"it is {TOKENS[ADA]} and {TOKENS[BOB]}\n", encoding="utf-8", newline="\n")
        store = StoreChatFilesInput(run_id=run_id, handle=env.handle, reply_id=UUID, names=["leak.txt"])
        await ActivityEnvironment().run(named[STORE_CHAT_FILES], store)
    (stored,) = _files(app.state.artifacts.path_for(run_prefix(run_id)) / "chat")
    assert gzip.decompress(stored.read_bytes()).decode() == "it is [scrubbed] and [scrubbed]\n"


async def test_an_agent_that_quotes_its_token_returns_and_logs_none_of_it(
    env: Env, client: httpx.AsyncClient, app: FastAPI, settings: Settings
) -> None:
    token = TOKENS[ADA]
    quoted = f"my header is Bearer {token}"
    # the log cuts a refused call's input at 500 characters: here in the middle of the token
    denial = ToolDenial(tool_name="Bash", tool_input={"command": "x" * 475 + token})
    leaks = {"final_message": quoted, "detail": quoted, "denials": (denial,)}
    answered = FakeHarness(result(answer={**DONE, "summary": quoted, "notes": [quoted]}, **leaks))
    interrupted = FakeHarness(result("interrupted", answer=None, **leaks))
    async with httpx.AsyncClient(transport=Api(app), base_url="http://test", headers=client.headers) as http:
        named = _registered(settings, http, env)
        place = PlaceChatAccessInput(run_id=env.handle.run_id, handle=env.handle, user_id=ADA)
        await ActivityEnvironment().run(named[PLACE_CHAT_ACCESS], place)

        async def turn(fake: FakeHarness, attempt: int) -> StepResult:
            fake.folder = env.tmp_path / str(attempt)
            fake.folder.mkdir()
            spec = env.input(attempt=attempt, harness=harness_value(command=fake.argv(), model="any"))
            return await ActivityEnvironment().run(named[AGENT_STEP], spec)

        got = await turn(answered, 1)
        with pytest.raises(ApplicationError) as failed:
            await turn(interrupted, 2)

    assert token not in got.model_dump_json()
    clean = "my header is Bearer [scrubbed]"
    assert (got.final_message, got.summary, got.outputs["notes"]) == (clean, clean, [clean])
    assert failed.value.type == AGENT_INTERRUPTED
    assert token not in str(failed.value)
    steps = settings.data_dir / "step-logs" / env.handle.run_id / "implement"
    first, second = [(steps / attempt / "output.log").read_text(encoding="utf-8") for attempt in ("1", "2")]
    assert "permission denied: Bash" in first
    assert "was interrupted" in second
    assert token[:8] not in first + second


class Placing:
    """`place_chat_access`, which writes nothing and keeps whose token each turn asked for."""

    def __init__(self) -> None:
        self.people: list[int | None] = []

    @activity.defn(name=PLACE_CHAT_ACCESS)
    async def place_chat_access(self, spec: PlaceChatAccessInput) -> None:
        self.people.append(spec.user_id)


def _said(text: str, user_id: int) -> SessionAction:
    return SessionAction(action=SessionActionType.SEND, text=text, author=f"person {user_id}", user_id=user_id)


async def test_a_turn_reads_fact_as_the_person_whose_message_it_answers() -> None:
    turns, placing = StoppableTurns(), Placing()
    env = await time_skipping_env()
    run = run_input().model_copy(update={"started_by_user": ADA, "factory_url": FACTORY})
    real = [turns.agent_step, turns.record_message, placing.place_chat_access]
    async with workers(env.client, FakeActivities(), LightPlanning, real=real, cached=False):
        handle = await env.client.start_workflow(LightPlanning.run, run, id="run-access", task_queue=WORKFLOW_QUEUE)

        async def send(action: SessionAction) -> SessionAck:
            return await handle.execute_update(SEND_MESSAGE, action, result_type=SessionAck)

        try:
            await turns.next()
            await send(_said("Also this.", BOB))  # before the first reply: the turn starts over as Bob
            await turns.next()
            turns.release.set()
            await _waiting(handle, 1)
            turns.release.clear()
            await send(_said("Go on.", ADA))
            await turns.next()
            assert (await send(_said("Then that.", BOB))).queued
            turns.release.set()
            await _waiting(handle, 3)
        finally:
            await terminate_if_running(handle)

    assert placing.people == [ADA, BOB, ADA, BOB]
    rules = turns.specs[-1].instructions_context or ""
    assert f"{CHAT_ACCESS_DIR}/{CURL_CONFIG}" in rules
    assert f"{FACTORY}/api/v1/projects/{run.project}/" in rules


async def test_without_accounts_a_chat_asks_for_no_token_and_says_it_has_no_access() -> None:
    turns, placing = Turns(), Placing()
    env = await time_skipping_env()
    real = [turns.agent_step, turns.record_message, placing.place_chat_access]
    async with workers(env.client, FakeActivities(), LightPlanning, real=real):
        handle = await env.client.start_workflow(
            LightPlanning.run, run_input(), id="run-no-access", task_queue=WORKFLOW_QUEUE
        )
        try:
            async with asyncio.timeout(20):
                await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)
    assert placing.people == []
    assert NO_ACCESS in (turns.specs[0].instructions_context or "")
