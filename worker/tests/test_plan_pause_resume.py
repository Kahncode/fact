"""The stock `chat` workflow's session ending idle or paused, keeping its draft, and a message resuming it."""

from datetime import UTC, datetime, timedelta

import pytest
from fact.core.activity_contract import (
    CHECKPOINT,
    NOTIFY,
    PREPARE_WORKSPACE,
    RECORD_OUTPUT,
    REPORT_STATUS,
    RESTORE_SESSION,
    SAVE_SESSION,
    TEARDOWN_WORKSPACE,
    WRITE_HANDOFF,
)
from fact.core.artifacts import session_key
from fact.core.conversation import RunInstruction
from fact.core.enums import OutputType, RunOutcome
from fact.core.gates import SessionActionType
from fact.core.saved_sessions import SavedSession
from plan_env import PROPOSAL, Chat, Planner, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env


def _session_outputs(fakes: FakeActivities) -> list[dict]:
    return [o.output.data for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.SESSION]


async def test_an_idle_session_stops_its_run_keeping_its_draft_and_tells_no_one() -> None:
    planner, fakes = Planner([{"reply": "Proposed.", "output": PROPOSAL}], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-idle")
        try:
            await _waiting(handle, 1)
            await env.sleep(timedelta(minutes=29))  # within `idle_stop`: still open
            await _waiting(handle, 1)
            assert fakes.of(TEARDOWN_WORKSPACE) == []
            await env.sleep(timedelta(minutes=2))
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (result.outcome, result.summary) == (RunOutcome.STOPPED, "stopped: idle")
    assert [c.planning for c in fakes.of(CHECKPOINT)] == [True, True]  # the turn's, then before saving the session
    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1"]
    ran_on = {"choice": "Opus", "harness": "claude-code"}
    saved = {"run_id": run_input().run_id, "stage_id": "chat", "session_id": "s-1", **ran_on, "files": []}
    assert _session_outputs(fakes) == [saved]
    assert fakes.of(NOTIFY) == []  # the draft waits in Chats: nothing is sent
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started"]  # no hold, no comment on the task
    assert len(fakes.of(WRITE_HANDOFF)) == len(fakes.of(TEARDOWN_WORKSPACE)) == 1
    assert "draft is saved" in planner.messages[-1].body


async def test_pause_stops_the_run_at_once_and_tells_no_one() -> None:
    planner, fakes = Planner([{"reply": "Proposed.", "output": PROPOSAL}], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-pause")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.PAUSE)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (result.outcome, result.summary) == (RunOutcome.STOPPED, "stopped: paused")
    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1"]
    assert fakes.of(NOTIFY) == []
    assert [r.event for r in fakes.of(REPORT_STATUS)] == ["run_started"]


@pytest.mark.parametrize("saved", [True, False], ids=["restored", "file-missing"])
async def test_a_message_resumes_the_draft_restoring_the_last_runs_agent_session(saved: bool) -> None:  # noqa: FBT001
    planner, fakes = Planner([{"reply": "Back where we were."}], []), FakeActivities()
    key = session_key("run-plan-old", "s-0")
    if saved:
        fakes.sessions[key] = "s-0"
    resumed = SavedSession(run_id="run-plan-old", stage_id="chat", session_id="s-0")
    said = RunInstruction(author="bea", at=datetime(2026, 12, 9, tzinfo=UTC), text="Also split the second task")
    update = {"proposal": PROPOSAL, "resumed_session": resumed, "resume_message": said}
    run = run_input().model_copy(update=update)
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run, "run-plan-resumed")
        try:
            opened = await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    (prepared,) = fakes.of(PREPARE_WORKSPACE)  # a fresh session folder: nothing of the last run stayed on disk
    assert (prepared.light, prepared.chat, prepared.repos[0].branch) == (True, True, run.repos[0].branch)
    (restore,) = fakes.of(RESTORE_SESSION)
    assert (restore.key, restore.session_id, restore.fallback) == (key, "s-0", True)
    assert opened.output is not None  # the stored proposal stands either way
    (opening,) = planner.turns
    if saved:  # the agent's own session, resumed with the message as its prompt
        assert (opening.resume_session_id, opening.message) == ("s-0", True)
        assert opening.context == said.text
    else:  # a new session from the stored proposal, in its instructions, with the message as its prompt
        assert (opening.resume_session_id, opening.message) == (None, True)
        assert "Your proposal from the last session" in (opening.instructions_context or "")
        assert opening.context == said.text
    assert [(m.author_type, m.author, m.body) for m in planner.messages[:1]] == [("person", "bea", said.text)]
