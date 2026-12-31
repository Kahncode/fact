"""fact's built-in `results` workflow (`builtin/.fact/workflows/results.py`, a chat on results) on fake activities."""

import importlib
import sys

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    OPEN_CHANGE_SET,
    RECORD_MESSAGE,
    SCRIPT_STEP,
    WRITE_RESULTS,
)
from fact.core.conversation import MessageSource, RecordMessageInput
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.git_inputs import CheckpointResult
from fact.core.results_files import WriteResultsInput, WrittenResults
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

sys.path.insert(0, str(REPO_ROOT / "builtin" / ".fact" / "workflows"))
Results = importlib.import_module("results").Results

ENDING = {"ending": {"name": "ship", "text": "It wins on every task.", "variants": ["short"]}}
PR_TEXT = {"title": "feat(fact): ship the short variant", "body": "Won 6 of 6."}


class Session:
    """The agent's turns: each answers the next of `outputs` (None: only a reply)."""

    def __init__(self, *outputs: dict | None) -> None:
        self.outputs = list(outputs)
        self.turns: list[AgentStepInput] = []
        self.checks: list[ScriptStepInput] = []
        self.messages: list[RecordMessageInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.turns.append(spec)
        output = self.outputs.pop(0)
        outputs = {"reply": "reply", "status": "done", "summary": "turn", **({"output": output} if output else {})}
        return StepResult(outcome=StepOutcome.PASSED, outputs=outputs, session_id="s-1")

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.checks.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, summary="passes")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)

    @activity.defn(name=WRITE_RESULTS)
    async def write_results(self, _spec: WriteResultsInput) -> WrittenResults:
        return WrittenResults()

    @property
    def real(self) -> list:
        return [self.agent_step, self.script_step, self.record_message, self.write_results]


def _input(*, changes_files: bool = False) -> RunInput:
    name = "results-comparison.12.1"
    task = Task(key=f"fact:widget/{name}", id=name, title="short against default", body="")
    update = {
        "project": "widget",
        "built_in": True,
        "task": task,
        "home_repo": REPO,
        "opening_context": "# Comparison 12",
        "changes_files": changes_files,
    }
    return run_input().model_copy(update=update)


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        waits = session is not None and not session.saving and session.state == SessionState.WAITING
        return waits and session.turns == turns

    status = await until_status(handle, ready, idle=True, timer=True)
    assert status.session is not None
    return status.session


async def _act(handle: WorkflowHandle, action: SessionActionType, text: str = "", label: str = "") -> None:
    said = SessionAction(action=action, text=text, author="Ada", label=label)
    await handle.execute_update(SEND_MESSAGE, said)


async def test_a_chat_changes_nothing_before_the_persons_click_then_edits_fact_and_opens_a_pr() -> None:
    session, fakes = Session(ENDING, PR_TEXT), FakeActivities()
    undone = CheckpointResult(recorded=True, refused="read-only", outside={REPO: [".fact/project.yaml"]})
    fakes.checkpoints = [undone]  # the discussion's turn changed a file all the same
    env = await time_skipping_env()
    async with workers(env.client, fakes, Results, real=session.real):
        handle = await env.client.start_workflow(
            Results.run, _input(), id="run-results", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            proposed = await _waiting(handle, 1)
            assert (proposed.discussing, proposed.can_commit, proposed.check_passed) == (True, False, None)
            assert not session.checks
            with pytest.raises(WorkflowUpdateFailedError):
                await _act(handle, SessionActionType.COMMIT)
            await _act(handle, SessionActionType.CHANGE, "Ship variant `short`.", "Ship")
            changed = await _waiting(handle, 2)
            assert (changed.discussing, changed.can_commit) == (False, True)
            with pytest.raises(WorkflowUpdateFailedError):  # it is taken once
                await _act(handle, SessionActionType.CHANGE, "Drop it.", "Drop")
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    discussed, edited = [c for c in fakes.of(CHECKPOINT) if c.planning][:2]
    assert (discussed.read_only, discussed.allowed_paths) == (True, [])
    assert (edited.read_only, edited.allowed_paths) == (False, [".fact/**"])
    assert "Ship variant `short`." in session.turns[1].context
    assert "its changes were undone" in session.turns[1].context
    assert [m.body for m in session.messages if m.source == MessageSource.ENDING] == ["Ship"]
    assert fakes.of(OPEN_CHANGE_SET)[0].title == PR_TEXT["title"]
    assert result.outcome == RunOutcome.SUCCEEDED


async def test_a_resumed_chat_that_already_changes_files_goes_on_changing_them() -> None:
    session, fakes = Session(None), FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Results, real=session.real):
        handle = await env.client.start_workflow(
            Results.run, _input(changes_files=True), id="run-results-2", task_queue=WORKFLOW_QUEUE
        )
        try:
            status = await _waiting(handle, 1)
        finally:
            await terminate_if_running(handle)

    assert not status.discussing
    assert not status.can_commit  # the agent wrote no PR title yet
    assert [c.allowed_paths for c in fakes.of(CHECKPOINT) if c.planning][:1] == [[".fact/**"]]
    assert session.checks


async def test_a_turn_that_changed_nothing_runs_no_check_and_keeps_open_pr_as_it_was() -> None:
    session, fakes = Session(PR_TEXT, None), FakeActivities()
    # the second turn's checkpoint leaves the clone at its head of the turn's start (`branch_heads`), nothing dirty
    fakes.checkpoints = [CheckpointResult(heads={REPO: "moved"}), CheckpointResult(heads={REPO: "start"})]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Results, real=session.real):
        handle = await env.client.start_workflow(
            Results.run, _input(changes_files=True), id="run-results-unchanged", task_queue=WORKFLOW_QUEUE
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "What does the variant change?")
            answered = await _waiting(handle, 2)
        finally:
            await terminate_if_running(handle)

    assert len(session.checks) == 1  # the opening turn's alone
    assert (answered.check_passed, answered.can_commit) == (True, True)
