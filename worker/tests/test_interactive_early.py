"""
A message sent before the agent's first reply joins the first turn: one prompt with every message, one reply.

While the session gets ready it waits for the prompt; while the turn's agent step runs, the step stops and the turn
starts over. After the first reply, and in a restored draft, a message is queued behind the turn.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import AGENT_STEP, PREPARE_WORKSPACE, RECORD_RUN_STARTED, RESTORE_SESSION
from fact.core.activity_inputs import RunStartedInput
from fact.core.conversation import AuthorType
from fact.core.gates import SessionActionType, SessionState
from fact.core.saved_sessions import SavedSession
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunInstruction, RunResult, StepResult
from fact.worker.loader import sandbox_runner
from gate_harness import until_status
from interactive_env import Turns, _waiting
from interactive_holds import Holds, act, held
from interactive_workflows import DraftPlanning, LightPlanning, OwnHarnessPlanning, Planning, PreparedPlanning
from standard_env import WORKFLOW_QUEUE
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer


class StoppableTurns(Turns):
    """Each agent step says it started and waits for `release`, heartbeating so a cancel reaches it."""

    def __init__(self) -> None:
        super().__init__()
        self.started: asyncio.Queue[AgentStepInput] = asyncio.Queue()
        self.release = asyncio.Event()
        self.stopped: list[int] = []  # the attempts a cancel stopped

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.started.put_nowait(spec)
        released = asyncio.create_task(self.release.wait())
        try:
            while not released.done():
                activity.heartbeat()
                await asyncio.wait([released], timeout=0.02)
        except asyncio.CancelledError:
            self.stopped.append(spec.attempt)
            raise
        finally:
            released.cancel()
        return await super().agent_step(spec)

    async def next(self) -> AgentStepInput:
        return await asyncio.wait_for(self.started.get(), timeout=10)


def _first(text: str) -> RunInstruction:
    return RunInstruction(text=text, author="Ada", at=datetime(2026, 12, 1, tzinfo=UTC))


def _said(turns: Turns, author: AuthorType) -> list[str]:
    return [m.body for m in turns.messages if m.author_type == author]


@pytest.mark.parametrize("planning", [Planning, OwnHarnessPlanning])  # with the context as instructions, and without
async def test_messages_before_the_first_reply_are_one_request_with_one_reply_across_worker_restarts(
    planning: type[Planning],
) -> None:
    """A worker without a cache replays the run's history at each task, as a restarted one does."""
    turns, fakes = StoppableTurns(), Holds()
    prepare = fakes.hold(PREPARE_WORKSPACE)
    env = await time_skipping_env()
    run = run_input().model_copy(update={"resume_message": _first("Help me.")})
    async with workers(env.client, fakes, planning, real=[turns.agent_step, turns.record_message], cached=False):
        handle = await env.client.start_workflow(
            planning.run, run, id=f"run-early-{planning.__name__}", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await held(prepare)
            joined = await act(handle, SessionActionType.SEND, "It is urgent.")
            prepare.release.set()
            first = await turns.next()
            again = await act(handle, SessionActionType.SEND, "Mind the budget.")
            second = await turns.next()
            opening = await until_status(handle, lambda s: s.session is not None)
            turns.release.set()
            replied = await _waiting(handle, 1)
            turns.release.clear()
            await act(handle, SessionActionType.SEND, "Now the widget.")
            later = await turns.next()
            queued = await act(handle, SessionActionType.SEND, "Then the gadget.")
            turns.release.set()
            await _waiting(handle, 3)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
            history = await handle.fetch_history()
        finally:
            await terminate_if_running(handle)

    assert (joined.queued, again.queued, queued.queued) == (False, False, True)
    assert first.context.endswith("Help me.\n\nIt is urgent.")
    assert second.context.endswith("Help me.\n\nIt is urgent.\n\nMind the budget.")
    assert (first.attempt, second.attempt, second.resume_session_id) == (1, 2, None)
    assert turns.stopped == [1]  # only the first turn is ever stopped
    assert opening.session is not None
    assert (opening.session.state, opening.session.joins_turn) == (SessionState.THINKING, True)
    assert (replied.turns, replied.joins_turn) == (1, False)
    assert (later.context, turns.specs[-1].context) == ("Now the widget.", "Then the gadget.")
    people = _said(turns, AuthorType.PERSON)
    assert people == ["Help me.", "It is urgent.", "Mind the budget.", "Now the widget.", "Then the gadget."]
    replies = _said(turns, AuthorType.AGENT)
    assert replies == ["What should it do?", "One task, then.", "Two tasks."]  # one to the first three messages
    replayer = Replayer(workflows=[planning], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner())
    await replayer.replay_workflow(history)


async def test_a_message_during_a_restored_drafts_first_turn_is_queued() -> None:
    turns, fakes = StoppableTurns(), Holds()
    env = await time_skipping_env()
    saved = SavedSession(run_id="r-0", stage_id="plan", session_id="s-0")
    run = run_input().model_copy(update={"resumed_session": saved, "resume_message": _first("Go on.")})
    async with workers(env.client, fakes, PreparedPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            PreparedPlanning.run, run, id="run-early-draft", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await turns.next()
            sent = await act(handle, SessionActionType.SEND, "And the widget.")
            turns.release.set()
            await _waiting(handle, 2)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert sent.queued
    assert [t.context for t in turns.specs] == ["Go on.", "And the widget."]
    assert turns.stopped == []


class HeldStart(Holds):
    """The run's start is recorded only once released: its interactive step has not opened meanwhile."""

    @activity.defn(name=RECORD_RUN_STARTED)
    async def record_run_started(self, spec: RunStartedInput) -> None:
        await self._hold(RECORD_RUN_STARTED)
        await super().record_run_started(spec)


async def test_a_message_sent_before_a_chats_step_opens_joins_its_first_turn() -> None:
    turns, fakes = Turns(), HeldStart()
    start = fakes.hold(RECORD_RUN_STARTED)
    env = await time_skipping_env()
    run = run_input().model_copy(update={"resume_message": _first("Help me.")})
    async with workers(env.client, fakes, LightPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            LightPlanning.run, run, id="run-early-ahead", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await held(start)
            await act(handle, SessionActionType.SEND, "It is urgent.")
            start.release.set()
            await _waiting(handle, 1)
            await act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert [t.context for t in turns.specs] == ["Help me.\n\nIt is urgent."]
    assert _said(turns, AuthorType.PERSON) == ["Help me.", "It is urgent."]


@pytest.mark.parametrize("while_running", [RECORD_RUN_STARTED, RESTORE_SESSION])  # before its step opens, and after
async def test_messages_while_a_draft_is_restored_queue_and_the_replaced_one_is_said(while_running: str) -> None:
    turns, fakes = Turns(), HeldStart()
    hold = fakes.hold(while_running)
    env = await time_skipping_env()
    saved = SavedSession(run_id="r-0", stage_id="plan", session_id="s-0")
    run = run_input().model_copy(update={"resumed_session": saved, "resume_message": _first("Go on.")})
    async with workers(env.client, fakes, DraftPlanning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            DraftPlanning.run, run, id=f"run-draft-{while_running}", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await held(hold)
            first = await act(handle, SessionActionType.SEND, "And the widget.")
            second = await act(handle, SessionActionType.SEND, "No, the gadget.")
            hold.release.set()
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert (first.queued, first.replaced, second.queued, second.replaced) == (True, False, True, True)
    assert [t.context for t in turns.specs] == ["Go on.", "No, the gadget."]
