"""
A chat on the first of several harnesses its machine can use (`fact.sdk.interactive_harness`).

It stays on the one it started on, and on a machine without that one a new session takes over with the whole context.
"""

from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import RECORD_OUTPUT
from fact.core.artifacts import session_key
from fact.core.conversation import RunInstruction
from fact.core.enums import OutputType
from fact.core.gates import SessionActionType
from fact.core.saved_sessions import SavedSession
from fact.core.types import RunInput
from harness_machines import BOTH, CLAUDE, CODEX_ALONE, Machines
from interactive_workflows import PreparedEither
from plan_env import Planner, _act, _waiting
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env

CONTEXT = "an idea"  # the step's own (`PreparedEither`)
FIRST = "Do we need Opus for it?"  # the message that started the run


def _input() -> RunInput:
    said = RunInstruction(author="ada", at=datetime(2026, 1, 1, tzinfo=UTC), text=FIRST)
    return run_input().model_copy(update={"resume_message": said})


async def _chat(
    planner: Planner, fakes: FakeActivities, usable: set[str], run: RunInput, says: str | None = None
) -> None:
    """Run the chat's first turn, one on `says`, then pause it."""
    machines = Machines(usable)
    env = await time_skipping_env()
    async with workers(env.client, fakes, PreparedEither, real=[*planner.real(), machines.can_use_harness]):
        handle = await env.client.start_workflow(
            PreparedEither.run, run, id="run-chat-harness", task_queue=WORKFLOW_QUEUE
        )
        try:
            await _waiting(handle, 1)
            if says is not None:
                await _act(handle, SessionActionType.SEND, says)
                await _waiting(handle, 2)
            await _act(handle, SessionActionType.PAUSE)
            await handle.result()
        finally:
            await terminate_if_running(handle)


async def test_a_chat_on_codex_alone_gets_its_context_in_the_prompt_once_and_its_draft_names_codex() -> None:
    planner, fakes = Planner([{"reply": "Yes."}, {"reply": "Because."}], []), FakeActivities()
    await _chat(planner, fakes, CODEX_ALONE, _input(), "Why?")

    first, second = planner.turns
    assert (first.harness.name, second.harness.name) == ("codex", "codex")
    assert first.instructions_context is None  # Codex takes none: its prompt holds them
    assert CONTEXT in first.context
    assert first.context.endswith(FIRST)
    assert (second.context, second.resume_session_id, second.instructions_context) == ("Why?", "s-1", None)
    (saved,) = [o.output.data for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.SESSION]
    assert saved["harness"] == "codex"


@pytest.mark.parametrize(
    ("drafted", "usable", "ran", "resumed"),
    [
        ("codex", BOTH, "codex", "s-0"),
        ("claude-code", CODEX_ALONE, "codex", None),
        ("codex", CLAUDE, "claude-code", None),
    ],
)
async def test_a_draft_goes_on_with_its_session_where_its_harness_is_and_else_starts_a_new_one_with_the_context(
    drafted: str, usable: set[str], ran: str, resumed: str | None
) -> None:
    planner, fakes = Planner([{"reply": "Yes."}], []), FakeActivities()
    fakes.sessions[session_key("run-old", "s-0")] = "s-0"
    saved = SavedSession(run_id="run-old", stage_id="plan", session_id="s-0", harness=drafted)
    await _chat(planner, fakes, usable, _input().model_copy(update={"resumed_session": saved}))

    (turn,) = planner.turns
    assert (turn.harness.name, turn.resume_session_id) == (ran, resumed)
    assert turn.context.endswith(FIRST)
    assert (CONTEXT in turn.context) == (resumed is None)  # the session it resumes has it already


async def test_a_chat_that_moves_to_the_other_harness_tells_the_new_agent_where_it_stands() -> None:
    planner, fakes = Planner([{"reply": "Yes, an app."}, {"reply": "Because."}], []), FakeActivities()
    machines = Machines(BOTH)
    env = await time_skipping_env()
    async with workers(env.client, fakes, PreparedEither, real=[*planner.real(), machines.can_use_harness]):
        handle = await env.client.start_workflow(
            PreparedEither.run, _input(), id="run-chat-moves", task_queue=WORKFLOW_QUEUE
        )
        try:
            await _waiting(handle, 1)
            machines.usable = CODEX_ALONE
            await _act(handle, SessionActionType.SEND, "Why?")
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    first, second = planner.turns
    assert (first.harness.name, second.harness.name) == ("claude-code", "codex")
    assert (second.resume_session_id, second.instructions_context) == (None, None)
    assert all(part in second.context for part in (CONTEXT, "Yes, an app.", "Why?"))
