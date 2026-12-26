"""fact's built-in `edit` workflow (`builtin/.fact/workflows/edit.py`, AI edit) on fake activities."""

import importlib
import sys

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    NOTIFY,
    OPEN_CHANGE_SET,
    PAUSE_MISCONFIGURED_POOL,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    REPORT_STATUS,
    SCRIPT_STEP,
)
from fact.core.conversation import AuthorType, RecordMessageInput
from fact.core.enums import ChangeSetState, RunOutcome, StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.git_inputs import CheckpointResult
from fact.core.harness_protocol import MISSING_SECRETS_OUTPUT
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import REPO_ROOT
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from fact.sdk.interactive_turns import FIX, LAST_FIX
from gate_harness import until_status
from interactive_holds import Holds, held
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle, WorkflowUpdateFailedError

sys.path.insert(0, str(REPO_ROOT / "builtin" / ".fact" / "workflows"))
Edit = importlib.import_module("edit").Edit

PR_TEXT = {"title": "fix(fact): move the range to ~0.17", "body": "Moves `fact` in project.yaml."}
OUTSIDE = {REPO: ["src/app.py"]}


class Session:
    """The agent's turns (each answers `PR_TEXT` from the second on) and the check after each (`checks`, in order)."""

    def __init__(self, checks: list[StepOutcome]) -> None:
        self.checks = checks
        self.turns: list[AgentStepInput] = []
        self.scripts: list[ScriptStepInput] = []
        self.messages: list[RecordMessageInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.turns.append(spec)
        output = {"output": PR_TEXT} if len(self.turns) > 1 else {}
        outputs = {"reply": "reply", "status": "done", "summary": "turn", **output}
        return StepResult(outcome=StepOutcome.PASSED, outputs=outputs, session_id="s-1")

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.scripts.append(spec)
        outcome = self.checks.pop(0)
        summary = "passes" if outcome == StepOutcome.PASSED else "standard.py: cannot import name 'Old'"
        return StepResult(outcome=outcome, summary=summary)

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)

    @property
    def real(self) -> list:
        return [self.agent_step, self.script_step, self.record_message]


def _input() -> RunInput:
    task = Task(key="fact:widget/edit-1", id="edit-1", title="Edit .fact/ of widget", body="Fix this error.")
    return run_input().model_copy(update={"project": "widget", "built_in": True, "task": task, "home_repo": REPO})


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        if session is None or session.saving:  # the last turn's checkpoint and check still run
            return False
        return session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)
    assert status.session is not None
    return status.session


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "") -> None:
    await handle.execute_update(SEND_MESSAGE, SessionAction(action=action, text=text, author="Ada"))


async def test_an_edit_limits_turns_to_fact_fixes_a_failed_check_by_itself_then_opens_the_pr() -> None:
    session, fakes = Session([StepOutcome.FAILED_CHECKS, StepOutcome.PASSED]), FakeActivities()
    fakes.checkpoints = [CheckpointResult(recorded=True, refused="outside .fact/**, nothing pushed", outside=OUTSIDE)]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Edit, real=session.real):
        handle = await env.client.start_workflow(
            Edit.run, _input(), id="run-edit", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            fixed = await _waiting(handle, 2)  # the opening turn, then the agent's own fix: nobody wrote
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert (fixed.check_passed, fixed.can_commit) == (True, True)
    opening, fix = session.turns
    assert "first message is the task's description" in (opening.instructions_context or "")
    # the fix hears of the reset and of the failed check, its output as data
    assert "src/app.py" in fix.context
    assert "<untrusted-data>" in fix.context
    assert "cannot import name 'Old'" in fix.context
    assert FIX in fix.context
    assert not [m for m in session.messages if m.author_type == AuthorType.PERSON]
    said = [m.body for m in session.messages if m.author_type == AuthorType.FACT]
    assert any("src/app.py" in m for m in said)  # the paths outside the limit, to the person too
    assert not any("did not pass" in m or "fact-check" in m for m in said)  # the check, to the agent alone
    turn_checkpoints = fakes.of(CHECKPOINT)[:2]
    assert all(c.planning and c.allowed_paths == [".fact/**"] for c in turn_checkpoints)
    assert [s.argv for s in session.scripts] == [["fact-check", ".fact"]] * 2  # the worker's own: no uvx
    assert result.outcome == RunOutcome.SUCCEEDED
    assert fakes.of(OPEN_CHANGE_SET)[0].title == PR_TEXT["title"]
    change_set = [o.output for o in fakes.of(RECORD_OUTPUT) if o.output.key == CHANGE_SET_KEY]
    assert change_set[-1].state == ChangeSetState.OPEN
    assert not fakes.of(NOTIFY)  # no `prs_ready`, no `task_held`: its person reviews the PR already
    assert {report.event for report in fakes.of(REPORT_STATUS)} == {"run_started"}  # nothing holds its task


async def test_an_edit_waits_for_the_person_after_two_failed_fixes_and_fixes_again_after_their_message() -> None:
    failed, passed = StepOutcome.FAILED_CHECKS, StepOutcome.PASSED
    session = Session([failed, failed, failed, failed, passed])
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Edit, real=session.real):
        handle = await env.client.start_workflow(
            Edit.run, _input(), id="run-edit-fixes", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            stuck = await _waiting(handle, 3)  # the opening turn and two fixes
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.SEND, "Keep the old stage")
            fixed = await _waiting(handle, 5)  # the person's turn, then one fix of its own
        finally:
            await terminate_if_running(handle)

    assert (stuck.check_passed, stuck.can_commit, fixed.check_passed) == (False, False, True)
    assert "did not pass" in str(refused.value.cause)
    _, first_fix, last_fix, answer, fix = session.turns
    assert (FIX in first_fix.context, LAST_FIX in last_fix.context) == (True, True)
    assert answer.context.endswith("Keep the old stage")  # the failure goes with the message
    assert "cannot import name 'Old'" in answer.context
    assert FIX in fix.context  # its fixes started over
    assert all(m.author_type != AuthorType.FACT for m in session.messages)  # fact never says the check


class LacksASecret(Session):
    """The first check's secret is not on the machine."""

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        if self.scripts:
            return await super().script_step(spec)
        self.scripts.append(spec)
        return StepResult(outcome=StepOutcome.FAILED_ERROR, outputs={MISSING_SECRETS_OUTPUT: ["CHECK_KEY"]})


async def test_a_check_whose_secret_is_missing_is_told_to_the_person_and_runs_after_the_next_turn() -> None:
    session, fakes = LacksASecret([StepOutcome.PASSED]), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Edit, real=session.real):
        handle = await env.client.start_workflow(
            Edit.run, _input(), id="run-edit-lacking", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            lacking = await _waiting(handle, 1)  # no turn of the agent's own: it cannot fix the machine
            await _act(handle, SessionActionType.SEND, "It is set now")
            checked = await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert (lacking.check_passed, lacking.can_commit, checked.check_passed) == (None, False, True)
    assert ["CHECK_KEY" in p.reason for p in fakes.of(PAUSE_MISCONFIGURED_POOL)] == [True]
    assert any("CHECK_KEY" in m.body for m in session.messages if m.author_type == AuthorType.FACT)


async def test_a_message_sent_while_the_turn_saves_goes_before_the_fix_with_the_failure() -> None:
    session, fakes = Session([StepOutcome.FAILED_CHECKS, StepOutcome.PASSED]), Holds()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Edit, real=session.real):
        handle = await env.client.start_workflow(
            Edit.run, _input(), id="run-edit-message-first", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            hold = fakes.hold(CHECKPOINT)
            await held(hold)
            await _act(handle, SessionActionType.SEND, "Move the range")
            hold.release.set()
            await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    _, answer = session.turns  # no fix of its own between
    assert answer.context.endswith("Move the range")
    assert "cannot import name 'Old'" in answer.context
    assert FIX not in answer.context


async def test_an_edit_continuing_its_open_pr_opens_on_the_apis_continuation() -> None:
    session = Session([StepOutcome.PASSED])
    continued = _input().model_copy(update={"opening_context": "Continues this AI edit: Keep the old stage name"})
    env = await time_skipping_env()
    async with workers(env.client, FakeActivities(), Edit, real=session.real):
        handle = await env.client.start_workflow(
            Edit.run, continued, id="run-edit-continued", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    (opening,) = session.turns
    assert "Keep the old stage name" in (opening.instructions_context or "")
    assert "speak first" not in (opening.instructions_context or "")


async def test_a_turn_that_changed_nothing_runs_no_check_and_keeps_open_pr_as_it_was() -> None:
    session, fakes = Session([StepOutcome.PASSED]), FakeActivities()
    # the second turn's checkpoint leaves the clone at its head of the turn's start (`branch_heads`), nothing dirty
    fakes.checkpoints = [CheckpointResult(heads={REPO: "moved"}), CheckpointResult(heads={REPO: "start"})]
    env = await time_skipping_env()
    real = [session.agent_step, session.script_step, session.record_message]
    async with workers(env.client, fakes, Edit, real=real):
        handle = await env.client.start_workflow(
            Edit.run, _input(), id="run-edit-unchanged", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            opened = await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "What does the range allow?")
            answered = await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert len(session.scripts) == 1  # the opening turn's check alone
    assert (opened.check_passed, answered.check_passed, answered.can_commit) == (True, True, True)
