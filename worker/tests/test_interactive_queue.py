"""
The `Interactive` step's turn ends with its reply: its checkpoint runs in the background, and a message is taken.

While the last turn saves, the session waits for the person: a message is recorded at once and its turn starts once
the save ended; Commit, Apply, Pause and Finish wait for it. A message sent while a turn runs (that message's turn,
waiting for the save, included) is held instead: a second replaces it, Cancel drops it. All of it survives a worker
restart (the workflow's state, rebuilt from its history). A stop during the save: `test_plan_turn_checkpoint`.
"""

import pytest
from fact.core.activity_contract import CHECKPOINT
from fact.core.conversation import AuthorType
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionPhase, SessionState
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

REAL = ("agent_step", "record_message")


async def _messages_during_the_save(handle: WorkflowHandle, fakes: Holds, turns: Turns) -> None:
    """Hold the opening turn's checkpoint; send a message (taken), then two more (held, the second replacing)."""
    hold = fakes.hold(CHECKPOINT)
    await held(hold)
    saving = await until_status(handle, lambda s: s.session is not None and s.session.saving)
    assert saving.session is not None
    assert (saving.session.state, saving.session.phase) == (SessionState.WAITING, None)
    for refused in (SessionActionType.COMMIT, SessionActionType.APPLY, SessionActionType.PAUSE):
        with pytest.raises(WorkflowUpdateFailedError) as error:  # they wait for the save
            await act(handle, refused)
        assert "being saved" in str(error.value.cause)
    taken = await act(handle, SessionActionType.SEND, "Plan the widget")
    assert not taken.queued
    sent = await until_status(handle, lambda _: any(m.body == "Plan the widget" for m in turns.messages))
    assert sent.session is not None  # recorded while the save still runs: the person sees it sent
    assert (sent.session.state, sent.session.phase) == (SessionState.THINKING, SessionPhase.CHECKPOINTING)
    first = await act(handle, SessionActionType.SEND, "Plan the gadget")
    second = await act(handle, SessionActionType.SEND, "Plan the gizmo")
    assert (first.queued, first.replaced, second.queued, second.replaced) == (True, False, True, True)
    ending = SessionAction(action=SessionActionType.SEND, text="Ship it", label="Ship")
    with pytest.raises(WorkflowUpdateFailedError):  # a button's never waits behind a turn: held, it would lose its name
        await handle.execute_update(SEND_MESSAGE, ending)
    assert len(turns.specs) == 1  # the message's turn waits for the save
    hold.release.set()


async def test_a_message_sent_while_the_last_turn_saves_is_taken_and_runs_once_the_save_ends() -> None:
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[getattr(turns, name) for name in REAL]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-saving", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _messages_during_the_save(handle, fakes, turns)
            answered = await _waiting(handle, 3)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert answered.queued is None
    assert [t.context for t in turns.specs[1:]] == ["Plan the widget", "Plan the gizmo"]
    people = [m.body for m in turns.messages if m.author_type == AuthorType.PERSON]
    assert people == ["Plan the widget", "Plan the gizmo"]  # the replaced one never joins the conversation


async def test_what_the_person_answered_during_a_turn_starts_one_of_its_own_before_the_queued_message() -> None:
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[getattr(turns, name) for name in REAL]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-answered", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            hold = fakes.hold(CHECKPOINT)
            await held(hold)
            await act(handle, SessionActionType.SEND, "Plan the widget")
            await act(handle, SessionActionType.SEND, "Plan the gadget")
            await act(handle, SessionActionType.ANSWERED, "I allowed this")
            hold.release.set()
            await _waiting(handle, 4)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert [t.context for t in turns.specs[1:]] == ["Plan the widget", "I allowed this", "Plan the gadget"]
    people = [m.body for m in turns.messages if m.author_type == AuthorType.PERSON]
    assert people == ["Plan the widget", "Plan the gadget"]  # the chat shows the answer as a row of its own


async def test_a_cancelled_message_never_runs() -> None:
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[getattr(turns, name) for name in REAL]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-cancel", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            hold = fakes.hold(CHECKPOINT)
            await held(hold)
            with pytest.raises(WorkflowUpdateFailedError):  # nothing queued yet
                await act(handle, SessionActionType.CANCEL)
            await act(handle, SessionActionType.SEND, "Plan the widget")
            await act(handle, SessionActionType.SEND, "Plan the gadget")
            await act(handle, SessionActionType.CANCEL)
            hold.release.set()
            waiting = await _waiting(handle, 2)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert waiting.queued is None
    assert [t.context for t in turns.specs[1:]] == ["Plan the widget"]
    assert [m.body for m in turns.messages if m.author_type == AuthorType.PERSON] == ["Plan the widget"]


async def test_a_worker_restart_during_the_save_ends_with_the_turns_work_pushed() -> None:
    """A worker without a cache replays the run's history at each task, as a restarted one does."""
    turns, fakes = Turns(), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[getattr(turns, name) for name in REAL], cached=False):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-replay", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _messages_during_the_save(handle, fakes, turns)
            await _waiting(handle, 3)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
            history = await handle.fetch_history()
        finally:
            await terminate_if_running(handle)

    assert len(fakes.of(CHECKPOINT)) == len(turns.specs)  # each turn's, the held one included
    assert [t.context for t in turns.specs[1:]] == ["Plan the widget", "Plan the gizmo"]
    replayer = Replayer(workflows=[Planning], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner())
    await replayer.replay_workflow(history)
