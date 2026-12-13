"""The `onboard` workflow's test world: the workflow, its own activities faked, and a run of it on fake activities."""

import asyncio
import importlib
import sys
from dataclasses import dataclass, field

from fact.core.activity_contract import (
    ACTIVATE_PROJECT,
    AGENT_STEP,
    DETECT_HOME,
    RECORD_GATE_OPENED,
    SCRIPT_STEP,
    SEED_HOME,
)
from fact.core.activity_inputs import GateOpenedInput
from fact.core.enums import StepOutcome
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.gates import ANSWER_GATE, GateAnswer, GateDecision
from fact.core.onboarding import (
    Activated,
    ActivateProjectInput,
    DetectHomeInput,
    Home,
    HomeState,
    ScaffoldResult,
    SeedHomeInput,
)
from fact.core.settings import REPO_ROOT
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import Client

sys.path.insert(0, str(REPO_ROOT / "factory" / ".fact" / "workflows"))
Onboard = importlib.import_module("onboard").Onboard

DIFF = "+name: widget\n"
NOTES = "- `test`: `npm test`, from `.github/workflows/ci.yml` (job `test`)"
CHOICES = {"task_source": "internal", "merging": "merge", "harness": "codex", "runner_pool": "local"}  # New project's


def _input() -> RunInput:
    task = Task(key="fact:_factory/onboard-widget", id="onboard-widget", title="Onboard widget", type="onboard")
    return run_input().model_copy(
        update={
            "project": FACTORY_PROJECT,
            "subject": "widget",
            "task": task,
            "home_repo": REPO,
            "onboarding_choices": CHOICES,
        }
    )


@dataclass
class Onboarding:
    """The onboarding's own activities, and the person answering its gates (`decisions`, by gate stage)."""

    home: Home
    diff: str = DIFF
    check_outcome: StepOutcome = StepOutcome.PASSED
    check_outcomes: list[StepOutcome] = field(default_factory=list)  # the first checks, in order, then `check_outcome`
    decisions: dict[str, GateDecision] = field(default_factory=dict)
    review_notes: list[str] = field(default_factory=list)  # each `review` rejected with this note, in order, first
    client: Client | None = None
    calls: list[tuple[str, object]] = field(default_factory=list)
    queues: dict[str, str] = field(default_factory=dict)  # stage -> the task queue its script ran on
    gates: list[GateOpenedInput] = field(default_factory=list)
    waiting_on_connect: asyncio.Event = field(default_factory=asyncio.Event)  # the run waits on `connect` now

    def of(self, name: str) -> list:
        return [spec for n, spec in self.calls if n == name]

    @activity.defn(name=DETECT_HOME)
    async def detect_home(self, spec: DetectHomeInput) -> Home:
        self.calls.append((DETECT_HOME, spec))
        return self.home

    @activity.defn(name=SEED_HOME)
    async def seed_home(self, spec: SeedHomeInput) -> None:
        self.calls.append((SEED_HOME, spec))

    @activity.defn(name=ACTIVATE_PROJECT)
    async def activate_project(self, spec: ActivateProjectInput) -> Activated:
        self.calls.append((ACTIVATE_PROJECT, spec))
        return Activated(project=spec.project, status="active")

    @activity.defn(name=SCRIPT_STEP)
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.calls.append((SCRIPT_STEP, spec))
        self.queues[spec.stage_id] = activity.info().task_queue
        if spec.stage_id == "check":
            outcome = self.check_outcomes.pop(0) if self.check_outcomes else self.check_outcome
            summary = "fact-check .fact" if outcome == StepOutcome.PASSED else "standard.py: cannot import name 'Old'"
            return StepResult(outcome=outcome, summary=summary)
        written = [".fact/project.yaml"] if self.diff and not spec.input.get("diff_only") else []
        result = ScaffoldResult(written=written, diff=self.diff)
        return StepResult(outcome=StepOutcome.PASSED, outputs={"result": result.model_dump(mode="json")})

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.calls.append((AGENT_STEP, spec))
        outputs = {"notes": NOTES} if spec.prompt_name == "write" else {}
        return StepResult(outcome=StepOutcome.PASSED, summary=f"{spec.prompt_name} done", outputs=outputs)

    @activity.defn(name=RECORD_GATE_OPENED)
    async def record_gate_opened(self, spec: GateOpenedInput) -> str:
        self.calls.append((RECORD_GATE_OPENED, spec))
        if spec.stage == "connect" and spec.waits:  # opened beside the stages, now waited on before `activate`
            self.waiting_on_connect.set()
            return f"step-{spec.gate_id}"
        self.gates.append(spec)
        decision, note = self.decisions.get(spec.stage), ""
        if spec.stage == "review" and self.review_notes:
            decision, note = GateDecision.REJECT, self.review_notes.pop(0)
        if decision is not None and self.client is not None:
            answer = GateAnswer(gate_id=spec.gate_id, decision=decision, note=note)
            await self.client.get_workflow_handle(activity.info().workflow_id).execute_update(ANSWER_GATE, answer)
        return f"step-{spec.gate_id}"


async def _run(
    onboarding: Onboarding, fakes: FakeActivities | None = None, *, connect: GateAnswer | None = None
) -> tuple[RunResult, FakeActivities]:
    """Run the onboarding; with `connect`, answer that gate once the run waits on it, not before."""
    fakes = fakes or FakeActivities(gate_decisions=None)
    real = [
        onboarding.detect_home,
        onboarding.seed_home,
        onboarding.activate_project,
        onboarding.script_step,
        onboarding.agent_step,
        onboarding.record_gate_opened,
    ]
    env = await time_skipping_env()
    async with workers(env.client, fakes, Onboard, real=real):
        onboarding.client = env.client
        handle = await env.client.start_workflow(
            Onboard.run, _input(), id="run-onboard", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        ended = asyncio.ensure_future(handle.result())  # awaited all along: the test server skips time meanwhile
        try:
            if connect is not None:
                await asyncio.wait(
                    {ended, asyncio.ensure_future(onboarding.waiting_on_connect.wait())}, return_when="FIRST_COMPLETED"
                )
                assert not ended.done(), "the run ended without waiting on `connect`"
                assert onboarding.of(ACTIVATE_PROJECT) == []  # not while `connect` is open, the PR merged or not
                await handle.execute_update(ANSWER_GATE, connect)
            result = await ended
        finally:
            await terminate_if_running(handle)
    return result, fakes


def _asked(onboarding: Onboarding) -> list[str]:
    """Return the gates a person answers in fact, without `connect` and the change set's wait for review on GitHub."""
    return [g.stage for g in onboarding.gates if g.stage not in {"wait_for_review", "connect"}]


def _gate(onboarding: Onboarding, stage: str) -> GateOpenedInput:
    return next(g for g in onboarding.gates if g.stage == stage)


def _home(state: HomeState, **update: object) -> Home:
    return Home(state=state, reason=f"the home is {state}", home=REPO, **update)


APPROVE = GateDecision.APPROVE
CONNECTED = {"connect": APPROVE}  # a runner connected, or a person chose Connect later, as soon as it opened
REVIEW = CONNECTED | {"review": APPROVE}
