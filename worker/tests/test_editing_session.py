"""An editing session (`Interactive(paths=...)`, `commit_pr`) on fake activities: its paths, its check and its PR."""

from fact.core.activity_contract import AGENT_STEP, CHECKPOINT, NOTIFY, OPEN_CHANGE_SET, RECORD_MESSAGE, SCRIPT_STEP
from fact.core.conversation import RecordMessageInput
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import SessionActionType
from fact.core.git_inputs import CheckpointResult
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.core.types import RunResult, StepResult
from interactive_workflows import Editing
from plan_env import _act, _waiting
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity

PR_TEXT = {"title": "fix(fact): move the range", "body": "Moves `fact` in project.yaml."}


class Session:
    """An agent whose first turn writes the PR's text and whose others only reply; every check passes."""

    def __init__(self) -> None:
        self.turns = 0
        self.checks: list[ScriptStepInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, _spec: AgentStepInput) -> StepResult:
        self.turns += 1
        output = {"output": PR_TEXT} if self.turns == 1 else {}
        outputs = {"reply": "reply", "status": "done", "summary": "turn", **output}
        return StepResult(outcome=StepOutcome.PASSED, outputs=outputs, session_id="s-1")

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.checks.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, summary="passes")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, _spec: RecordMessageInput) -> None:
        return None


async def test_a_turn_that_changed_nothing_runs_no_check_and_the_commit_still_opens_the_pr() -> None:
    session, fakes = Session(), FakeActivities()
    # the second turn's checkpoint leaves the clone at its head of the turn's start (`branch_heads`), nothing dirty
    fakes.checkpoints = [CheckpointResult(heads={REPO: "moved"}), CheckpointResult(heads={REPO: "start"})]
    env = await time_skipping_env()
    real = [session.agent_step, session.script_step, session.record_message]
    async with workers(env.client, fakes, Editing, real=real):
        handle = await env.client.start_workflow(
            Editing.run, run_input(), id="run-editing", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.SEND, "What does the range allow?")
            answered = await _waiting(handle, 2)
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert len(session.checks) == 1  # the opening turn's alone
    assert (answered.check_passed, answered.can_commit) == (True, True)
    assert [c.allowed_paths for c in fakes.of(CHECKPOINT) if c.planning][:2] == [[".fact/**"]] * 2
    assert fakes.of(OPEN_CHANGE_SET)[0].title == PR_TEXT["title"]
    assert result.outcome == RunOutcome.SUCCEEDED
    assert not fakes.of(NOTIFY)  # its person reviews the PR already
