"""The stock `chat` workflow's checkpoint after each turn: after the reply, in the background, refusing Commit plan; a stop."""

import asyncio

import pytest
from fact.core.activity_contract import AGENT_STEP, CHECKPOINT, RECORD_MESSAGE, WRITE_HANDOFF
from fact.core.activity_inputs import HandoffInput
from fact.core.conversation import AuthorType, RecordMessageInput
from fact.core.enums import RunOutcome
from fact.core.gates import SessionActionType, SessionState
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.run_output_keys import ENDED
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunResult, StepResult
from gate_harness import until_status
from plan_env import PROPOSAL, Chat, Planner, _act, _proposals, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.api.enums.v1 import EventType
from temporalio.client import WorkflowHandle, WorkflowUpdateFailedError


async def _taken(handle: WorkflowHandle, event_type: EventType) -> None:
    """Wait until the workflow has handled an event of `event_type`: a workflow task completed after it."""
    async with asyncio.timeout(10):
        while True:
            types = [e.event_type async for e in handle.fetch_history_events()]
            if event_type in types and EventType.EVENT_TYPE_WORKFLOW_TASK_COMPLETED in types[types.index(event_type) :]:
                return
            await asyncio.sleep(0.05)


class HeldCheckpoint(Planner):
    """Holds each checkpoint until released, noting it in `order` beside the messages and the handoff note."""

    def __init__(self, turns: list[dict]) -> None:
        super().__init__(turns, [])
        self.held, self.release = asyncio.Event(), asyncio.Event()

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.order.append(spec.author_type)
        self.messages.append(spec)

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:  # noqa: ARG002
        self.order.append("checkpoint")
        self.held.set()
        await self.release.wait()
        self.order.append("pushed")
        return CheckpointResult()

    @activity.defn(name=WRITE_HANDOFF)
    async def write_handoff(self, spec: HandoffInput) -> None:  # noqa: ARG002
        self.order.append("handoff")

    def real(self) -> list:
        return [*super().real(), self.checkpoint, self.write_handoff]


async def test_a_turns_reply_is_recorded_before_its_checkpoint_which_takes_no_commit_meanwhile() -> None:
    planner, fakes = (
        HeldCheckpoint([{"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True}]),
        FakeActivities(),
    )
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-held-checkpoint")
        try:
            await asyncio.wait_for(planner.held.wait(), timeout=10)
            assert planner.order == [AuthorType.AGENT, "checkpoint"]  # the reply first, then the push
            assert [p["create"][0]["title"] for p in _proposals(fakes)] == [
                PROPOSAL["create"][0]["title"]
            ]  # stored too
            status = await until_status(handle, lambda s: s.session is not None)
            assert status.session is not None
            session = status.session  # the person has the turn back while it saves
            assert (session.state, session.reply, session.phase) == (SessionState.WAITING, "Proposed.", None)
            assert (session.saving, session.can_commit) == (True, False)
            with pytest.raises(WorkflowUpdateFailedError) as refused:  # not against an unpushed branch
                await _act(handle, SessionActionType.COMMIT)
            assert "being saved: Commit plan waits" in str(refused.value.cause)
            planner.release.set()
            assert (await _waiting(handle, 1)).can_commit
        finally:
            await terminate_if_running(handle)

    assert len(planner.turns) == 1


async def test_a_stop_during_a_turns_checkpoint_waits_for_its_push_before_the_handoff() -> None:
    planner, fakes = HeldCheckpoint([{"reply": "Proposed.", "output": PROPOSAL}]), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-stop-checkpoint")
        try:
            await asyncio.wait_for(planner.held.wait(), timeout=10)
            await handle.cancel(reason="enough")
            await _taken(handle, EventType.EVENT_TYPE_WORKFLOW_EXECUTION_CANCEL_REQUESTED)  # while the push is held
            planner.release.set()
            result: RunResult = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.STOPPED
    assert planner.order.index("pushed") < planner.order.index("handoff")


class HeldTurn(HeldCheckpoint):
    """Holds its one turn until `answer`, its checkpoints going through."""

    def __init__(self, turn: dict) -> None:
        super().__init__([turn])
        self.release.set()
        self.working, self.answer = asyncio.Event(), asyncio.Event()

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.working.set()
        await self.answer.wait()
        return await super().agent_step(spec)


@pytest.mark.parametrize(("reason", "pushes"), [("enough", 1), (ENDED, 0)])
async def test_a_stop_during_a_turn_pushes_its_work_unless_the_person_ended_the_chat(reason: str, pushes: int) -> None:
    planner, fakes = HeldTurn({"reply": "You need the App.", "output": {"end_chat": True}}), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), f"run-plan-stop-turn-{reason}")
        try:
            await asyncio.wait_for(planner.working.wait(), timeout=10)
            await handle.cancel(reason=reason)
            await _taken(handle, EventType.EVENT_TYPE_WORKFLOW_EXECUTION_CANCEL_REQUESTED)
            planner.answer.set()
            result: RunResult = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.STOPPED
    assert planner.order.count("pushed") == pushes


async def test_a_file_over_githubs_size_limit_keeps_the_chat_and_is_told_to_the_person_and_the_agent() -> None:
    planner = Planner([{"reply": "Proposed.", "output": PROPOSAL}, {"reply": "Taken out."}], [])
    fakes = FakeActivities(checkpoints=[CheckpointResult(recorded=True, too_large="acme/widget: big.bin (120.00 MB)")])
    env = await time_skipping_env()
    async with workers(env.client, fakes, Chat, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-too-large")
        try:
            await _waiting(handle, 1)
            assert len(fakes.of(CHECKPOINT)) == 1
            await _act(handle, SessionActionType.SEND, "Go on")
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    told = [m.body for m in planner.messages if m.author_type == AuthorType.FACT]
    assert ["big.bin (120.00 MB)" in body for body in told] == [True]
    assert "big.bin (120.00 MB)" in planner.turns[1].context
