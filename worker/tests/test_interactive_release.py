"""
The `Interactive` step's idle window and Pause.

An idle or paused session releases its slot and workspace, and a message resumes it in a fresh one (a planning
session's run stops instead: `test_plan_pause_resume.py`).
"""

from datetime import timedelta

from fact.core.activity_contract import (
    PREPARE_WORKSPACE,
    RECORD_RUN_SLOT,
    RESTORE_SESSION,
    SAVE_SESSION,
    TEARDOWN_WORKSPACE,
)
from fact.core.gates import SessionActionType
from fact.core.types import RunResult
from gate_harness import until_status
from interactive_env import Turns, _act, _waiting
from interactive_workflows import LightPlanning
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env


async def test_an_idle_session_releases_its_slot_and_workspace_and_a_message_resumes_it_in_a_fresh_one() -> None:
    turns, fakes = Turns(), FakeActivities()
    env = await time_skipping_env()
    run = run_input().model_copy(update={"idle_stop": timedelta(minutes=10)})
    async with workers(env.client, fakes, LightPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            LightPlanning.run, run, id="run-interactive-idle", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await env.sleep(timedelta(minutes=9))  # within the window: nothing given back
            await _waiting(handle, 1)
            assert fakes.of(TEARDOWN_WORKSPACE) == []
            await env.sleep(timedelta(minutes=2))
            await until_status(handle, lambda _: bool(fakes.of(TEARDOWN_WORKSPACE)), idle=True)
            released = len(fakes.calls)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1"]  # saved before the teardown
    assert [(s.ask, s.past_cap) for s in fakes.of(RECORD_RUN_SLOT)] == [(False, False), (True, True)]
    first, fresh = fakes.of(PREPARE_WORKSPACE)
    assert first.light
    assert fresh.light
    assert (PREPARE_WORKSPACE, fresh) in fakes.calls[released:]  # prepared again for the message
    assert [s.session_id for s in fakes.of(RESTORE_SESSION)] == ["s-1"]
    resumed = turns.specs[1]
    assert (resumed.resume_session_id, resumed.message) == ("s-1", True)
    assert resumed.message_at is not None


async def test_pause_releases_the_slot_and_workspace_at_once_and_a_message_resumes_it() -> None:
    turns, fakes = Turns(), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LightPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            LightPlanning.run, run_input(), id="run-interactive-pause", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.PAUSE)
            await until_status(handle, lambda _: bool(fakes.of(TEARDOWN_WORKSPACE)), idle=True)
            await _act(handle, SessionActionType.PAUSE)  # paused already: nothing more to release
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert [s.session_id for s in fakes.of(SAVE_SESSION)] == ["s-1"]
    assert [(s.ask, s.past_cap) for s in fakes.of(RECORD_RUN_SLOT)] == [(False, False), (True, True)]
    first, fresh = fakes.of(PREPARE_WORKSPACE)  # a fresh workspace for the message
    assert first.light
    assert fresh.light
    assert (turns.specs[1].resume_session_id, turns.specs[1].message) == ("s-1", True)
