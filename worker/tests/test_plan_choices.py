"""
fact's planner offers choices (`Interactive(choices=...)`), and a pick follows the chat.

A pick runs from its message's turn on, in the same harness session, is kept with the draft, and the workflow refuses
an unknown one, another harness's and one missing a secret.
"""

import pytest
from fact.core.activity_contract import RECORD_OUTPUT
from fact.core.enums import OutputType
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType
from fact.core.harness_spec import FACT_HARNESS
from plan_env import PROPOSAL, Plan, Planner, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.client import WorkflowUpdateFailedError


async def test_a_pick_runs_from_its_message_s_turn_in_the_same_session_and_stays_with_the_draft() -> None:
    planner, fakes = (
        Planner([{"reply": "Proposed.", "output": PROPOSAL}, {"reply": "On Sonnet."}], []),
        FakeActivities(),
    )
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-choices")
        try:
            opened = await _waiting(handle, 1)
            action = SessionAction(action=SessionActionType.SEND, text="Go on", author="Ada", choice="Sonnet")
            await handle.execute_update(SEND_MESSAGE, action)
            answered = await _waiting(handle, 2)
            await _act(handle, SessionActionType.PAUSE)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (opened.choice, answered.choice) == ("Opus", "Sonnet")  # a new chat starts on the default
    assert [t.harness.model for t in planner.turns] == ["opus", "sonnet"]
    assert planner.turns[1].resume_session_id == "s-1"  # the same harness session, another model
    (saved,) = [o.output.data for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.SESSION]
    assert saved["choice"] == "Sonnet"  # the draft resumes on it


async def test_the_workflow_refuses_an_unknown_pick_another_harness_s_and_one_no_pool_can_run() -> None:
    planner, fakes = Planner([{"reply": "Proposed.", "output": PROPOSAL}], []), FakeActivities()
    run = run_input().model_copy(update={"choices_off": {"Sonnet": "No runner pool has Claude Code (SONNET_KEY)"}})
    env = await time_skipping_env()
    refused: list[str] = []
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run, "run-plan-choices-refused")
        try:
            await _waiting(handle, 1)
            for choice in ("Haiku", "Sol", "Sonnet"):
                action = SessionAction(action=SessionActionType.SEND, text="Go on", author="Ada", choice=choice)
                with pytest.raises(WorkflowUpdateFailedError) as exc:
                    await handle.execute_update(SEND_MESSAGE, action)
                refused.append(str(exc.value.cause))
        finally:
            await terminate_if_running(handle)

    assert "'Haiku' is not a choice of this chat" in refused[0]
    assert "New chat only: this one runs on Claude Code" in refused[1]
    assert "No runner pool has Claude Code (SONNET_KEY)" in refused[2]
    assert len(planner.turns) == 1


async def test_a_chat_starts_on_the_pick_its_first_message_carries() -> None:
    planner, fakes = Planner([{"reply": "Proposed.", "output": PROPOSAL}], []), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input().model_copy(update={"choice": "Astra"}), "run-plan-choices-start")
        try:
            opened = await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    assert opened.choice == "Astra"
    harness = planner.turns[0].harness
    assert (harness.command, harness.model) == ((FACT_HARNESS, "codex"), "gpt-6.3-astra")
