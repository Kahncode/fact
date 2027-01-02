"""
The files a person attaches to a chat's message (`docs/spec/chat-files.md`): in the workspace before the turn, and told.

The activity runs on the local runner against the real API; the workflow with a stand-in that says what it was given.
"""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from agent_env import (
    Env,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
)
from fact.core.activity_contract import PLACE_ATTACHED
from fact.core.attached_files import ATTACHED_DIR, PlaceAttachedInput, PlacedAttached, attached_key, safe_name
from fact.core.chat_files import AttachedFile, ChatFile
from fact.core.gates import SEND_MESSAGE, SessionAck, SessionAction, SessionActionType
from fact.core.saved_sessions import SavedSession
from fact.core.types import RunInput, RunInstruction
from fact.worker.activities.attached_files import AttachedFileActivities
from fact.worker.reporting import StepReporter
from fastapi import FastAPI
from interactive_env import _waiting
from interactive_workflows import LightPlanning, Planning, PreparedPlanning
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

SHOT = ChatFile(id="a1", name="shot.png", media_type="image/png", size=2_100_000)
NOTES = ChatFile(id="a2", name="notes.pdf", media_type="application/pdf", size=900)
SHOT_PATH = f"{ATTACHED_DIR}/a1/shot.png"
NOTES_PATH = f"{ATTACHED_DIR}/a2/notes.pdf"
AT = datetime(2026, 12, 1, tzinfo=UTC)


async def _place(env: Env, client: httpx.AsyncClient, *files: AttachedFile, attempt: int = 1) -> PlacedAttached:
    activities = AttachedFileActivities(env.runner, StepReporter("http://test", client))
    running = ActivityEnvironment()
    running.info = running.info.__class__(**{**vars(running.info), "attempt": attempt})
    spec = PlaceAttachedInput(run_id=env.handle.run_id, handle=env.handle, files=list(files))
    return await running.run(activities.place_attached, spec)


def _files(root: Path) -> set[Path]:
    return {path for path in root.rglob("*") if path.is_file()}


@pytest.mark.parametrize(
    "name",
    ["../../out.txt", "..", "C:\\temp\\out.txt", 'a:b*?"<c>|.txt', "CON.txt", ".env", "end. ", "l\nine`.md", "é" * 200],
)
async def test_a_file_is_written_inside_its_folder_beside_the_clones_whatever_its_name(
    env: Env, client: httpx.AsyncClient, app: FastAPI, name: str
) -> None:
    run = env.handle.run_id
    app.state.artifacts.put_bytes(attached_key(run, "a1", name), b"\x00bytes")
    root = Path(env.handle.root)
    before = _files(root)

    assert await _place(env, client, AttachedFile(id="a1", name=name, size=6, run_id=run)) == PlacedAttached()

    (written,) = _files(root) - before
    assert written.parent == root / ATTACHED_DIR / "a1"
    assert written.read_bytes() == b"\x00bytes"
    assert not set('<>:"|?*\\\n').intersection(written.name)
    assert not written.name.startswith(".")
    assert not written.name.endswith((".", " "))
    assert written.stem.upper() != "CON"
    assert safe_name(written.name) == written.name


async def test_a_file_the_store_does_not_give_is_tried_again_then_named_and_the_others_are_written(
    env: Env, client: httpx.AsyncClient, app: FastAPI
) -> None:
    run = env.handle.run_id
    app.state.artifacts.put_bytes(attached_key(run, NOTES.id, NOTES.name), b"notes")
    files = [AttachedFile(**each.model_dump(), run_id=run) for each in (SHOT, NOTES)]

    with pytest.raises(ApplicationError):
        await _place(env, client, *files)
    assert (await _place(env, client, *files, attempt=2)).missing == [SHOT.id]
    assert (Path(env.handle.root) / NOTES_PATH).read_bytes() == b"notes"


class Placing:
    """`place_attached`, which writes nothing and keeps each file it was given with its run; `gone` are not read."""

    def __init__(self, *gone: str) -> None:
        self.given: list[list[tuple[str, str]]] = []
        self.gone = list(gone)

    @activity.defn(name=PLACE_ATTACHED)
    async def place_attached(self, spec: PlaceAttachedInput) -> PlacedAttached:
        self.given.append([(each.run_id, each.id) for each in spec.files])
        return PlacedAttached(missing=self.gone)


def _send(text: str, *files: ChatFile) -> SessionAction:
    return SessionAction(action=SessionActionType.SEND, text=text, author="Ada", files=list(files))


def _resuming(*earlier: AttachedFile) -> dict[str, object]:
    saved = SavedSession(run_id="r-0", stage_id="plan", session_id="s-0", files=list(earlier))
    return {"resumed_session": saved, "resume_message": RunInstruction(text="", author="Ada", at=AT, files=[SHOT])}


async def test_files_reach_the_workspace_and_the_prompt_with_a_first_an_early_a_sent_and_a_queued_message() -> None:
    turns, placing = StoppableTurns(), Placing()
    env = await time_skipping_env()
    first = RunInstruction(text="Look.", author="Ada", at=AT, files=[SHOT])
    run = run_input().model_copy(update={"resume_message": first})
    third, fourth = (NOTES.model_copy(update={"id": each}) for each in ("a3", "a4"))
    real = [turns.agent_step, turns.record_message, placing.place_attached]
    async with workers(env.client, FakeActivities(), LightPlanning, real=real, cached=False):
        handle = await env.client.start_workflow(LightPlanning.run, run, id="run-attached", task_queue=WORKFLOW_QUEUE)

        async def send(action: SessionAction) -> SessionAck:
            return await handle.execute_update(SEND_MESSAGE, action, result_type=SessionAck)

        try:
            await turns.next()
            await send(_send("", NOTES))  # before the first reply: files alone
            opening = await turns.next()
            turns.release.set()
            await _waiting(handle, 1)
            turns.release.clear()
            await send(_send("/review now", third))
            command = await turns.next()
            assert (await send(_send("And this.", fourth))).queued
            turns.release.set()
            await _waiting(handle, 3)
        finally:
            await terminate_if_running(handle)

    assert placing.given == [[(run.run_id, each)] for each in ("a1", "a2", "a3", "a4")]  # each once in this workspace
    assert "Look." in opening.context
    assert opening.context.index(SHOT_PATH) < opening.context.index(NOTES_PATH)
    assert "2.1 MB" in opening.context
    assert command.context.startswith("/review now\n")
    assert f"{ATTACHED_DIR}/a3/notes.pdf" in command.context
    assert turns.specs[-1].context.startswith("And this.\n")
    assert f"{ATTACHED_DIR}/a4/notes.pdf" in turns.specs[-1].context
    said = [(m.body, [f.id for f in m.files]) for m in turns.messages if m.author == "Ada"]
    assert said == [("Look.", ["a1"]), ("", ["a2"]), ("/review now", ["a3"]), ("And this.", ["a4"])]


@pytest.mark.parametrize("gone", [False, True])
async def test_a_resumed_draft_gets_its_earlier_files_back_and_is_told_once_of_those_deleted(*, gone: bool) -> None:
    turns, placing = StoppableTurns(), Placing()
    turns.release.set()
    env = await time_skipping_env()
    earlier = AttachedFile(**NOTES.model_dump(), run_id="r-0", deleted=gone)
    run: RunInput = run_input().model_copy(update=_resuming(earlier))
    real = [turns.agent_step, turns.record_message, placing.place_attached]
    async with workers(env.client, FakeActivities(), PreparedPlanning, real=real):
        handle = await env.client.start_workflow(
            PreparedPlanning.run, run, id=f"run-attached-draft-{gone}", task_queue=WORKFLOW_QUEUE
        )
        try:
            await _waiting(handle, 1)
            await handle.execute_update(SEND_MESSAGE, _send("Go on."), result_type=SessionAck)
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    restored = [] if gone else [("r-0", NOTES.id)]
    assert placing.given == [[*restored, (run.run_id, SHOT.id)]]
    opening, later = (spec.context for spec in turns.specs)
    assert SHOT_PATH in opening
    assert ("deleted" in opening and NOTES_PATH in opening) is gone
    assert later == "Go on."


async def test_a_message_with_neither_words_nor_files_is_refused_and_a_file_not_read_is_told() -> None:
    turns, placing = StoppableTurns(), Placing(SHOT.id)
    turns.release.set()
    env = await time_skipping_env()
    real = [turns.agent_step, turns.record_message, placing.place_attached]
    async with workers(env.client, FakeActivities(), Planning, real=real):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-attached-blank", task_queue=WORKFLOW_QUEUE
        )
        try:
            await _waiting(handle, 1)
            with pytest.raises(Exception, match="Workflow update failed"):
                await handle.execute_update(SEND_MESSAGE, _send(" "), result_type=SessionAck)
            await handle.execute_update(SEND_MESSAGE, _send("Look.", SHOT), result_type=SessionAck)
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert "could not be put in the workspace" in turns.specs[-1].context
