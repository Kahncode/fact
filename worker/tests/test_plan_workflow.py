"""fact's stock `plan` workflow (`.fact/workflows/plan.py`): a light workspace, planning checkpoints, Apply, Finish."""

import importlib

from fact.core.activity_contract import (
    AGENT_STEP,
    APPLY_PROPOSAL,
    CHECKPOINT,
    PREPARE_WORKSPACE,
    RECORD_MESSAGE,
    SHELL_STEP,
    AgentStepInput,
    CheckpointResult,
    RecordMessageInput,
)
from fact.core.conversation import AuthorType
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, WorkflowStatus
from fact.core.proposal import ApplyProposalInput, ApplyResult
from fact.core.types import RunResult, StepResult
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE, load_standard
from standard_harness import FakeActivities, workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle

load_standard()  # puts `.fact/workflows/` on the path, so the sandbox can import `plan` again
Plan = importlib.import_module("plan").Plan

PROPOSAL = {"create": [{"ref": "api", "title": "feat(api): the widget route", "ready": True}]}
TURNS = [{"reply": "Round 1: 1.1 Which storage? Recommended: Postgres."}, {"reply": "Proposed.", "output": PROPOSAL}]
REFUSED = "core/app.py is outside the planning paths"


class Planner:
    """The fake harness's turns, the conversation and the task source's Apply."""

    def __init__(self) -> None:
        self.turns: list[AgentStepInput] = []
        self.messages: list[RecordMessageInput] = []
        self.applied: list[ApplyProposalInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        outputs = {"status": "done", "summary": "turn", **TURNS[len(self.turns)]}
        self.turns.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, summary="turn", outputs=outputs, session_id="s-1")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        self.applied.append(spec)
        return ApplyResult(created={"api": "gh:acme/widget#9"}, dropped_labels={"gh:acme/widget#9": ["type:security"]})


async def _waiting(handle: WorkflowHandle, turns: int) -> WorkflowStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        return session is not None and session.state == SessionState.WAITING and session.turns == turns

    return await until_status(handle, ready, idle=True, timer=True)  # the idle window's timer runs


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "") -> None:
    await handle.execute_update(SEND_MESSAGE, SessionAction(action=action, text=text, author="Ada"))


async def test_plan_converses_applies_the_proposal_and_finishes_on_a_light_workspace() -> None:
    planner, fakes = Planner(), FakeActivities(checkpoints=[CheckpointResult(refused=REFUSED)])
    real = [planner.agent_step, planner.record_message, planner.apply_proposal]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await env.client.start_workflow(
            Plan.run, run_input(), id="run-plan", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "1.1 yes")
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.APPLY)
            after_apply = await _waiting(handle, 2)
            await _act(handle, SessionActionType.FINISH)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED  # the Apply's tasks are its output
    assert [o.data["created"] for o in result.outputs] == [{"api": "gh:acme/widget#9"}]
    assert [t.prompt_name for t in planner.turns] == ["plan", "plan"]
    assert REFUSED in planner.turns[1].context  # the agent hears its checkpoint pushed nothing
    assert planner.turns[1].context.endswith("1.1 yes")
    assert after_apply.session is not None
    assert after_apply.session.applied == {
        "created": {"api": "gh:acme/widget#9"},
        "edited": [],
        "dropped_labels": {"gh:acme/widget#9": ["type:security"]},
    }
    [applied] = planner.applied
    assert (applied.run_id, applied.project, applied.notify) == ("run-1", "acme", False)  # the person just applied
    assert [t.ref for t in applied.proposal.create] == ["api"]
    said = [m.body for m in planner.messages if m.author_type == AuthorType.FACT]
    assert any("gh:acme/widget#9" in body for body in said)
    assert any(body.startswith("Labels not written") and "type:security" in body for body in said)  # said apart
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1
    assert not [s for s in fakes.of(SHELL_STEP) if s.check == "setup"]  # light: no setup
    assert [c.planning for c in fakes.of(CHECKPOINT)] == [True, True]  # one per turn, to the default branch
