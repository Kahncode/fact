"""
The `Interactive` step's queued message: one sent while a turn runs is held and runs as the next turn.

It waits for the turn's checkpoint, a second replaces it, Cancel drops it, and it survives a worker restart (the
workflow's state, rebuilt from its history).
"""

import pytest
from fact.core.activity_contract import CHECKPOINT
from fact.core.conversation import AuthorType
from fact.core.gates import SessionActionType, SessionPhase, SessionState
from fact.core.types import RunResult
from fact.worker.loader import sandbox_runner
from gate_harness import until_status
from interactive_env import Turns, _waiting
from interactive_holds import Holds, act, held
from interactive_workflows import Planning
from standard_env import WORKFLOW_QUEUE
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.client import WorkflowHandle, WorkflowUpdateFailedError
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer


async def _queue_during_the_checkpoint(handle: WorkflowHandle, fakes: Holds, turns: Turns) -> None:
    """Hold the opening turn's checkpoint, queue two messages (the second replaces the first), then release it."""
    hold = fakes.hold(CHECKPOINT)
    await held(hold)
    first = await act(handle, SessionActionType.SEND, "Plan the widget")
    second = await act(handle, SessionActionType.SEND, "Plan the gadget")
    assert (first.queued, first.replaced, second.queued, second.replaced) == (True, False, True, True)
    status = await until_status(handle, lambda s: s.session is not None and s.session.queued is not None)
    assert status.session is not None
    assert (status.session.state, status.session.phase) == (SessionState.THINKING, SessionPhase.CHECKPOINTING)
    assert status.session.queued is not None
    assert (status.session.queued.text, status.session.queued.author) == ("Plan the gadget", "Ada")
    for refused in (SessionActionType.COMMIT, SessionActionType.APPLY, SessionActionType.PAUSE):
        with pytest.raises(WorkflowUpdateFailedError):  # nothing but a message while a turn runs
            await act(handle, refused)
    assert len(turns.specs) == 1  # the queued message waits for the checkpoint
    hold.release.set()


async def test_a_message_sent_during_a_turn_runs_as_the_next_turn_once_its_checkpoint_ends() -> None:
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-queued", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _queue_during_the_checkpoint(handle, fakes, turns)
            answered = await _waiting(handle, 2)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert answered.queued is None
    assert [t.context for t in turns.specs[1:]] == ["Plan the gadget"]
    people = [m.body for m in turns.messages if m.author_type == AuthorType.PERSON]
    assert people == ["Plan the gadget"]  # the replaced one never joins the conversation


async def test_a_cancelled_message_never_runs() -> None:
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-cancel", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            hold = fakes.hold(CHECKPOINT)
            await held(hold)
            with pytest.raises(WorkflowUpdateFailedError):  # nothing queued yet
                await act(handle, SessionActionType.CANCEL)
            await act(handle, SessionActionType.SEND, "Plan the widget")
            await act(handle, SessionActionType.CANCEL)
            hold.release.set()
            waiting = await _waiting(handle, 1)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert waiting.queued is None
    assert len(turns.specs) == 1
    assert all(m.author_type != AuthorType.PERSON for m in turns.messages)


async def test_a_queued_message_survives_a_worker_restart() -> None:
    """A worker without a cache replays the run's history at each task, as a restarted one does."""
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    real = [turns.agent_step, turns.record_message]
    async with workers(env.client, fakes, Planning, real=real, cached=False):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-replay", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _queue_during_the_checkpoint(handle, fakes, turns)
            await _waiting(handle, 2)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
            history = await handle.fetch_history()
        finally:
            await terminate_if_running(handle)

    assert [t.context for t in turns.specs[1:]] == ["Plan the gadget"]
    replayer = Replayer(workflows=[Planning], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner())
    await replayer.replay_workflow(history)
