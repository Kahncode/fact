"""
The `Interactive` step: turns, Apply and Finish through `send_message`.

Turns resume one session, and every message joins the conversation (the idle window: `test_interactive_release.py`).
"""

import asyncio

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    RECORD_MESSAGE,
    AgentStepInput,
    CheckpointResult,
    RecordMessageInput,
)
from fact.core.conversation import AuthorType, MessageSource
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState
from fact.core.types import RunResult, StepResult
from gate_harness import until_status
from interactive_env import Turns, _act, _waiting
from interactive_workflows import OwnHarnessPlanning, Planning
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError


async def test_an_interactive_step_converses_applies_and_returns_the_last_output_at_finish() -> None:
    turns = Turns()
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            opened = await _waiting(handle, 1)
            assert (opened.reply, opened.output, opened.can_apply) == ("What should it do?", None, False)
            with pytest.raises(WorkflowUpdateFailedError):  # nothing to apply yet
                await _act(handle, SessionActionType.APPLY)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.SEND, "Split it")
            split = await _waiting(handle, 3)
            assert (split.output, split.can_apply, split.session_id) == ({"tasks": ["a", "b"]}, True, "s-1")
            await _act(handle, SessionActionType.APPLY)
            await _waiting(handle, 3)
            await _act(handle, SessionActionType.SEND, "One more")
            await _waiting(handle, 4)
            await _act(handle, SessionActionType.FINISH)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.summary == "a,b,c"
    opening, *replies = turns.specs
    assert (opening.prompt_name, opening.resume_session_id, opening.message) == ("plan", None, False)
    assert "an idea" in opening.context
    assert "output" in (opening.output_schema or {})["properties"]
    assert [(t.resume_session_id, t.message) for t in replies] == [("s-1", True)] * 3
    # Claude Code keeps the session's agent alive for the idle window, from the opening turn on
    assert {t.keep_alive_s for t in turns.specs} == {run_input().idle_stop.total_seconds()}
    assert [t.context for t in replies[:2]] == ["Plan the widget", "Split it"]
    assert "created a, b" in replies[2].context  # the agent hears of the Apply with the next message
    assert replies[2].context.endswith("One more")
    said = [(m.author_type, m.author, m.body) for m in turns.messages]
    assert said == [
        (AuthorType.AGENT, "Plan", "What should it do?"),
        (AuthorType.PERSON, "Ada", "Plan the widget"),
        (AuthorType.AGENT, "Plan", "One task, then."),
        (AuthorType.PERSON, "Ada", "Split it"),
        (AuthorType.AGENT, "Plan", "Two tasks."),
        (AuthorType.FACT, "fact", "created a, b"),
        (AuthorType.PERSON, "Ada", "One more"),
        (AuthorType.AGENT, "Plan", "Three tasks."),
    ]
    assert {m.source for m in turns.messages} == {MessageSource.SESSION}
    assert len({m.key for m in turns.messages}) == len(turns.messages)


class HeldMessage(Turns):
    """Holds the recording of the person's message until released."""

    def __init__(self) -> None:
        super().__init__()
        self.held, self.release = asyncio.Event(), asyncio.Event()

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        if spec.author_type == AuthorType.PERSON:
            self.held.set()
            await self.release.wait()
        self.messages.append(spec)


async def test_a_second_send_is_refused_while_the_first_is_being_recorded() -> None:
    turns = HeldMessage()
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-held", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await asyncio.wait_for(turns.held.wait(), timeout=10)
            with pytest.raises(WorkflowUpdateFailedError):
                await _act(handle, SessionActionType.SEND, "Plan the widget")
            turns.release.set()
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert [t.message for t in turns.specs] == [False, True]  # the opening turn and one answer: no second turn


async def test_an_edit_replaces_the_output_and_the_agent_hears_of_it_with_the_next_message() -> None:
    turns = Turns()
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-edit", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            with pytest.raises(WorkflowUpdateFailedError):  # not a Proposal
                await handle.execute_update(
                    SEND_MESSAGE, SessionAction(action=SessionActionType.EDIT, output={"tasks": "a"})
                )
            edit = SessionAction(action=SessionActionType.EDIT, output={"tasks": ["a", "z"]}, author="Ada")
            await handle.execute_update(SEND_MESSAGE, edit)
            edited = await until_status(
                handle, lambda s: s.session is not None and s.session.output == {"tasks": ["a", "z"]}
            )
            assert edited.session is not None
            assert (edited.session.state, edited.session.can_apply) == (SessionState.WAITING, True)
            await _act(handle, SessionActionType.SEND, "Looks right?")
            await _waiting(handle, 3)
            await _act(handle, SessionActionType.FINISH)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.summary == "a,b"  # the agent's reply after the edit gave its own output again
    heard = turns.specs[2].context
    assert "The person edited your output" in heard
    assert '"z"' in heard
    assert heard.endswith("Looks right?")
    assert all("edited" not in m.body for m in turns.messages)  # an edit is no message of the conversation


class FailingOpening(Turns):
    """The opening turn's activity fails; the turns after it answer."""

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if not self.specs:
            self.specs.append(spec)
            msg = "the harness crashed"
            raise ApplicationError(msg, non_retryable=True)
        return await super().agent_step(spec)


async def test_a_failed_turn_is_said_then_checkpointed_and_the_person_may_try_again() -> None:
    turns, fakes = FailingOpening(), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-failed", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            assert len(fakes.of(CHECKPOINT)) == 1  # the failed turn's work is pushed all the same
            await _act(handle, SessionActionType.SEND, "Try again")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    failed = turns.messages[0]
    assert failed.author_type == AuthorType.FACT
    assert "the harness crashed" in failed.body
    assert len(fakes.of(CHECKPOINT)) == len(turns.specs)  # one per turn, the failed one included


async def test_a_checkpoints_merge_conflict_is_said_after_the_reply_and_to_the_agent_with_the_next_message() -> None:
    turns, fakes = Turns(), FakeActivities()
    fakes.checkpoints = [CheckpointResult(conflict="docs/spec.md conflicts")]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Planning, real=[turns.agent_step, turns.record_message]):
        handle = await env.client.start_workflow(
            Planning.run, run_input(), id="run-interactive-conflict", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            opened = await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert opened.conflict == "docs/spec.md conflicts"
    reply, note, *_ = turns.messages
    assert (reply.author_type, note.author_type) == (AuthorType.AGENT, AuthorType.FACT)
    assert "docs/spec.md conflicts" in note.body
    assert "docs/spec.md conflicts" in turns.specs[1].context


async def test_a_harness_that_keeps_no_session_alive_runs_each_turn_as_a_batch_session() -> None:
    turns = Turns()
    env = await time_skipping_env()
    real = [turns.agent_step, turns.record_message]
    async with workers(env.client, FakeActivities(), OwnHarnessPlanning, real=real):
        handle = await env.client.start_workflow(
            OwnHarnessPlanning.run, run_input(), id="run-own-harness", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "Plan the widget")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            await handle.result()
        finally:
            await terminate_if_running(handle)

    assert [(t.harness.name, t.resume_session_id, t.keep_alive_s) for t in turns.specs] == [
        ("my-agent", None, None),
        ("my-agent", "s-1", None),
    ]
