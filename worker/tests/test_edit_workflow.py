"""The factory's `edit` workflow (`factory/.fact/workflows/edit.py`, AI edit) on fake activities."""

import importlib
import sys

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    NOTIFY,
    OPEN_CHANGE_SET,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    REPORT_STATUS,
    SCRIPT_STEP,
)
from fact.core.conversation import AuthorType, RecordMessageInput
from fact.core.enums import ChangeSetState, RunOutcome, StepOutcome
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.git_inputs import CheckpointResult
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import REPO_ROOT
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle, WorkflowUpdateFailedError

sys.path.insert(0, str(REPO_ROOT / "factory" / ".fact" / "workflows"))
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


def _input() -> RunInput:
    task = Task(key="fact:_factory/edit-1", id="edit-1", title="Edit .fact/ of widget", body="")
    return run_input().model_copy(
        update={"project": FACTORY_PROJECT, "subject": "widget", "task": task, "home_repo": REPO}
    )


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        return session is not None and session.state == SessionState.WAITING and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)
    assert status.session is not None
    return status.session


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "") -> None:
    await handle.execute_update(SEND_MESSAGE, SessionAction(action=action, text=text, author="Ada"))


async def test_an_edit_limits_turns_to_fact_refuses_open_pr_until_the_check_passes_then_opens_the_pr() -> None:
    session, fakes = Session([StepOutcome.FAILED_CHECKS, StepOutcome.PASSED]), FakeActivities()
    fakes.checkpoints = [CheckpointResult(recorded=True, refused="outside .fact/**, nothing pushed", outside=OUTSIDE)]
    env = await time_skipping_env()
    real = [session.agent_step, session.script_step, session.record_message]
    async with workers(env.client, fakes, Edit, real=real):
        handle = await env.client.start_workflow(
            Edit.run, _input(), id="run-edit", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            opened = await _waiting(handle, 1)
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.SEND, "Move the range")
            fixed = await _waiting(handle, 2)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert "did not pass" in str(refused.value.cause)
    assert (opened.check_passed, opened.can_commit, fixed.check_passed, fixed.can_commit) == (False, False, True, True)
    opening, second = session.turns
    assert "speak first" in (opening.instructions_context or "")  # no first message: the agent opens
    # the agent hears of the reset and of the failed check with the next message
    assert "src/app.py" in second.context
    assert "cannot import name 'Old'" in second.context
    assert any(m.author_type == AuthorType.FACT and "src/app.py" in m.body for m in session.messages)
    turn_checkpoints = fakes.of(CHECKPOINT)[:2]
    assert all(c.planning and c.allowed_paths == [".fact/**"] for c in turn_checkpoints)
    assert [s.argv for s in session.scripts] == [["fact-check", ".fact"]] * 2  # the worker's own: no uvx
    assert result.outcome == RunOutcome.SUCCEEDED
    assert fakes.of(OPEN_CHANGE_SET)[0].title == PR_TEXT["title"]
    change_set = [o.output for o in fakes.of(RECORD_OUTPUT) if o.output.key == CHANGE_SET_KEY]
    assert change_set[-1].state == ChangeSetState.OPEN
    assert not fakes.of(NOTIFY)  # no `prs_ready`, no `task_held`: its person reviews the PR already
    assert {report.event for report in fakes.of(REPORT_STATUS)} == {"run_started"}  # nothing holds its task


async def test_an_edit_continuing_its_open_pr_opens_on_the_apis_continuation() -> None:
    session = Session([StepOutcome.PASSED])
    continued = _input().model_copy(update={"opening_context": "Continues this AI edit: Keep the old stage name"})
    env = await time_skipping_env()
    async with workers(
        env.client, FakeActivities(), Edit, real=[session.agent_step, session.script_step, session.record_message]
    ):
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
