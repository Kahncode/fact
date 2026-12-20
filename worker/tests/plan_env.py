"""The `plan` workflow's test world: the workflow, a fake planner for its turns and its commit, and session helpers."""

import importlib

from fact.core.activity_contract import (
    AGENT_STEP,
    APPLY_PROPOSAL,
    LAND_PLAN,
    MERGE_PLAN_PR,
    OPEN_PLAN_PR,
    READ_STARTED_TASKS,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    WAIT_FOR_CI,
)
from fact.core.change_set_inputs import CIPoll, WaitForCIInput
from fact.core.conversation import RecordMessageInput
from fact.core.enums import OutputType, StepOutcome
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType, SessionState, SessionStatus
from fact.core.plan_inputs import (
    LandPlanInput,
    LandPlanResult,
    MergePlanPRInput,
    MergePlanPRResult,
    OpenPlanPRInput,
    OpenPlanPRResult,
)
from fact.core.proposal import ApplyProposalInput, ApplyResult
from fact.core.started_tasks import StartedTasks, StartedTasksInput
from fact.core.step_inputs import AgentStepInput
from fact.core.types import PRRef, RunInput, RunResult, StepResult
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE, load_standard
from standard_fakes import FakeActivities
from standard_inputs import BRANCH, REPO
from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.exceptions import ApplicationError

load_standard()  # puts `.fact/workflows/` on the path, so the sandbox can import `plan` again
Plan = importlib.import_module("plan").Plan

PROPOSAL = {"create": [{"ref": "api", "title": "feat(api): the widget route", "ready": True}]}
PUSHED = LandPlanResult(pushed={REPO: "work1"}, branches={REPO: BRANCH})
PR = PRRef(repo=REPO, number=8, url=f"https://github.com/{REPO}/pull/8", head_sha="work1")


class Planner:
    """The fake harness's turns, the conversation, the landing, its PR and the task source, in the order they ran."""

    def __init__(
        self,
        turns: list[dict],
        lands: list[LandPlanResult],
        apply_failures: int = 0,
        opens: list[OpenPlanPRResult] | None = None,
    ) -> None:
        self.answers, self.lands, self.apply_failures, self.opens = turns, lands, apply_failures, opens or []
        self.turns: list[AgentStepInput] = []
        self.messages: list[RecordMessageInput] = []
        self.order: list[str] = []
        self.landed: list[LandPlanInput] = []
        self.opened: list[OpenPlanPRInput] = []
        self.merged: list[MergePlanPRInput] = []
        self.applied: list[ApplyProposalInput] = []
        self.started: list[StartedTasks] = []  # what each read of the started tasks answers, in turn; then none
        self.read_started: list[StartedTasksInput] = []
        self.apply_errors: list[ApplicationError] = []  # what each Apply raises, in turn, before `apply_failures`

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        answer = dict(self.answers[len(self.turns)])
        outputs = {"status": "done", "summary": "turn", **answer}
        self.turns.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, summary="turn", outputs=outputs, session_id="s-1")

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self.messages.append(spec)

    @activity.defn(name=LAND_PLAN)
    async def land_plan(self, spec: LandPlanInput) -> LandPlanResult:
        self.order.append("land")
        self.landed.append(spec)
        return self.lands.pop(0) if self.lands else PUSHED

    @activity.defn(name=OPEN_PLAN_PR)
    async def open_plan_pr(self, spec: OpenPlanPRInput) -> OpenPlanPRResult:
        self.order.append("open_pr")
        self.opened.append(spec)
        return self.opens.pop(0) if self.opens else OpenPlanPRResult(pr=PR)

    @activity.defn(name=WAIT_FOR_CI)
    async def wait_for_ci(self, spec: WaitForCIInput) -> CIPoll:
        self.order.append(spec.stage_id)
        return CIPoll(result=StepResult(outcome=StepOutcome.PASSED, summary="no CI checks"), done=True)

    @activity.defn(name=MERGE_PLAN_PR)
    async def merge_plan_pr(self, spec: MergePlanPRInput) -> MergePlanPRResult:
        self.order.append("merge")
        self.merged.append(spec)
        return MergePlanPRResult(merged="squashed1")

    def real(self) -> list:
        return [
            self.agent_step,
            self.record_message,
            self.land_plan,
            self.open_plan_pr,
            self.wait_for_ci,
            self.merge_plan_pr,
            self.apply_proposal,
            self.read_started_tasks,
        ]

    @activity.defn(name=READ_STARTED_TASKS)
    async def read_started_tasks(self, spec: StartedTasksInput) -> StartedTasks:
        self.read_started.append(spec)
        return self.started.pop(0) if self.started else StartedTasks()

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        self.order.append("apply")
        self.applied.append(spec)
        if self.apply_errors:
            raise self.apply_errors.pop(0)
        if self.apply_failures:
            self.apply_failures -= 1
            msg = "GitHub is down"
            raise ApplicationError(msg, non_retryable=True)
        return ApplyResult(created={"api": "gh:acme/widget#9"})


async def _waiting(handle: WorkflowHandle, turns: int) -> SessionStatus:
    def ready(status: object) -> bool:
        session = getattr(status, "session", None)
        if session is None or session.saving:  # the last turn's checkpoint and check still run
            return False
        return session.state == SessionState.WAITING and session.turns == turns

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
