"""
fact's stock `plan` workflow (`.fact/workflows/plan.py`): a light workspace, work-branch checkpoints, one Commit plan.

The proposal is stored after every turn and edit; nothing lands or reaches the tracker before the commit, which lands
the spec first, then writes the tasks, and is retried by committing again after a failure.
"""

import importlib

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    APPLY_PROPOSAL,
    CHECKPOINT,
    LAND_PLAN,
    PREPARE_WORKSPACE,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    SHELL_STEP,
    AgentStepInput,
    LandPlanInput,
    LandPlanResult,
    RecordMessageInput,
)
from fact.core.conversation import AuthorType
from fact.core.enums import OutputType, RunOutcome, StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.proposal import ApplyProposalInput, ApplyResult
from fact.core.types import RunInput, RunResult, StepResult
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE, load_standard
from standard_harness import FakeActivities, workers
from standard_inputs import issue_run_input, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle, WorkflowUpdateFailedError
from temporalio.exceptions import ApplicationError

load_standard()  # puts `.fact/workflows/` on the path, so the sandbox can import `plan` again
Plan = importlib.import_module("plan").Plan

PROPOSAL = {"create": [{"ref": "api", "title": "feat(api): the widget route", "ready": True}]}
EDITED = {"create": [{"ref": "api", "title": "feat(api): the widget route, edited", "ready": True}]}
OUTSIDE = "the plan changes files outside the planning paths (docs/**), nothing was pushed: acme/widget: core/app.py"


class Planner:
    """The fake harness's turns, the conversation, the landing and the task source, in the order they ran."""

    def __init__(self, turns: list[dict], lands: list[LandPlanResult], apply_failures: int = 0) -> None:
        self.answers, self.lands, self.apply_failures = turns, lands, apply_failures
        self.turns: list[AgentStepInput] = []
        self.messages: list[RecordMessageInput] = []
        self.order: list[str] = []
        self.landed: list[LandPlanInput] = []
        self.applied: list[ApplyProposalInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        outputs = {"status": "done", "summary": "turn", **self.answers[len(self.turns)]}
        self.turns.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, summary="turn", outputs=outputs, session_id="s-1")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)

    @activity.defn(name=LAND_PLAN)
    async def land_plan(self, spec: LandPlanInput) -> LandPlanResult:
        self.order.append("land")
        self.landed.append(spec)
        return self.lands.pop(0) if self.lands else LandPlanResult()

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        self.order.append("apply")
        self.applied.append(spec)
        if self.apply_failures:
            self.apply_failures -= 1
            msg = "GitHub is down"
            raise ApplicationError(msg, non_retryable=True)
        return ApplyResult(created={"api": "gh:acme/widget#9"})


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        return session is not None and session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)  # the idle window's timer runs
    assert status.session is not None
    return status.session


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "", output: dict | None = None) -> None:
    await handle.execute_update(SEND_MESSAGE, SessionAction(action=action, text=text, author="Ada", output=output))


def _proposals(fakes: FakeActivities) -> list[dict]:
    return [o.output.data for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.PROPOSAL]


async def _start(env: object, run: RunInput, run_id: str) -> WorkflowHandle:
    return await env.client.start_workflow(  # type: ignore[attr-defined]
        Plan.run, run, id=run_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
    )


async def test_plan_stores_its_proposal_and_writes_nothing_before_a_commit_that_lands_then_writes_the_tasks() -> None:
    turns = [
        {"reply": "Round 1: 1.1 Which storage? Recommended: Postgres.", "plan_complete": False},
        {"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True},
        {"reply": "Still complete?", "plan_complete": False},
        {"reply": "Complete.", "plan_complete": True},
    ]
    planner, fakes = (
        Planner(turns, [LandPlanResult(refused={"acme/widget": ["core/app.py"]}, problem=OUTSIDE)], 1),
        FakeActivities(),
    )
    real = [planner.agent_step, planner.record_message, planner.land_plan, planner.apply_proposal]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input(), "run-plan")
        try:
            await _waiting(handle, 1)
            with pytest.raises(WorkflowUpdateFailedError):  # no proposal, no plan complete
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.SEND, "1.1 yes")
            complete = await _waiting(handle, 2)
            assert (complete.plan_complete, complete.can_commit, complete.can_apply) == (True, True, False)
            for refused in (SessionActionType.APPLY, SessionActionType.FINISH):  # a planning session only commits
                with pytest.raises(WorkflowUpdateFailedError):
                    await _act(handle, refused)
            await _act(handle, SessionActionType.EDIT, output=EDITED)
            edited = EDITED["create"][0]["title"]
            await until_status(
                handle, lambda s: s.session is not None and edited in str(s.session.output), idle=True, timer=True
            )
            await _act(handle, SessionActionType.SEND, "Anything else?")
            cleared = await _waiting(handle, 3)
            assert (cleared.plan_complete, cleared.can_commit) == (False, False)
            with pytest.raises(WorkflowUpdateFailedError):  # the message cleared it
                await _act(handle, SessionActionType.COMMIT)
            assert (planner.order, planner.applied) == ([], [])  # nothing landed or written before a commit
            await _act(handle, SessionActionType.SEND, "Finish it")
            await _waiting(handle, 4)
            for problem in ("core/app.py", "GitHub is down"):  # outside the paths; then landed, the tracker fails
                await _act(handle, SessionActionType.COMMIT)
                assert problem in ((await _waiting(handle, 4)).commit_error or "")
            await _act(handle, SessionActionType.COMMIT)  # retried: lands nothing new, writes the tasks
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    tasks = [o.data for o in result.outputs if o.output_type == OutputType.TASKS]
    assert tasks == [{"created": {"api": "gh:acme/widget#9"}, "edited": []}]
    assert planner.order == ["land", "land", "apply", "land", "apply"]  # each commit lands before it writes
    assert [spec.attempt for spec in planner.landed] == [1, 2, 3]
    assert planner.applied[-1].proposal.create[0].title == EDITED["create"][0]["title"]  # the edit is what commits
    assert planner.applied[-1].task_key == run_input().task.key
    stored = [[t["title"] for t in p["create"]] for p in _proposals(fakes)]
    titles = [PROPOSAL["create"][0]["title"], EDITED["create"][0]["title"]]
    assert stored == [titles[:1], titles[1:]]  # after each turn and edit that changed it; unchanged, nothing sent
    said = [m.body for m in planner.messages if m.author_type == AuthorType.FACT]
    assert any("core/app.py" in body for body in said)
    assert any("GitHub is down" in body for body in said)
    assert any(body.startswith("Committed the plan") and "gh:acme/widget#9" in body for body in said)
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1
    assert not [s for s in fakes.of(SHELL_STEP) if s.check == "setup"]  # light: no setup
    assert all(c.planning for c in fakes.of(CHECKPOINT))  # one per turn, to the work branch


async def test_a_commit_conflict_sends_the_agent_a_turn_to_resolve_it() -> None:
    turns = [
        {"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True},
        {"reply": "Resolved the merge.", "plan_complete": True},
    ]
    conflict = LandPlanResult(conflict={"acme/widget": ["docs/spec.md"]}, problem="the merge stopped: docs/spec.md")
    planner, fakes = Planner(turns, [conflict]), FakeActivities()
    real = [planner.agent_step, planner.record_message, planner.land_plan, planner.apply_proposal]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input(), "run-plan-conflict")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            await _waiting(handle, 2)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert "docs/spec.md" in planner.turns[1].context
    assert planner.order == ["land", "land", "apply"]


async def test_a_commit_that_would_leave_its_tracker_task_an_idea_is_refused() -> None:
    turns = [{"reply": "Proposed.", "output": PROPOSAL, "plan_complete": True}]
    planner, fakes = Planner(turns, []), FakeActivities()
    real = [planner.agent_step, planner.record_message, planner.land_plan, planner.apply_proposal]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, issue_run_input(), "run-plan-idea")
        try:
            opened = await _waiting(handle, 1)
            assert opened.can_commit is False
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            assert "does not say what becomes of gh:acme/widget#5" in str(refused.value.cause)
        finally:
            await terminate_if_running(handle)

    assert planner.order == []


async def test_a_continued_session_starts_from_its_stored_proposal() -> None:
    planner, fakes = (
        Planner([{"reply": "Where were we? Your proposal stands.", "plan_complete": True}], []),
        FakeActivities(),
    )
    real = [planner.agent_step, planner.record_message, planner.land_plan, planner.apply_proposal]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=real):
        handle = await _start(env, run_input().model_copy(update={"proposal": PROPOSAL}), "run-plan-continued")
        try:
            opened = await _waiting(handle, 1)
            assert opened.output is not None
            assert opened.output["create"][0]["title"] == PROPOSAL["create"][0]["title"]
            assert opened.can_commit  # the opening turn said complete, the stored proposal is the one to commit
        finally:
            await terminate_if_running(handle)

    opening = planner.turns[0].context
    assert "Your proposal from the last session" in opening
    assert PROPOSAL["create"][0]["title"] in opening  # the opening turn reads it
    assert [p["create"][0]["title"] for p in _proposals(fakes)] == [PROPOSAL["create"][0]["title"]]  # stored again
