"""The factory's `onboard` workflow (`factory/.fact/workflows/onboard.py`) on fake activities."""

import importlib
import sys
from dataclasses import dataclass, field

import pytest
from fact.core.activity_contract import (
    ACTIVATE_PROJECT,
    AGENT_STEP,
    DETECT_HOME,
    OPEN_CHANGE_SET,
    PREPARE_WORKSPACE,
    RECORD_GATE_OPENED,
    SCRIPT_STEP,
    SEED_HOME,
    AgentStepInput,
    GateOpenedInput,
    ScriptStepInput,
)
from fact.core.enums import OutputType, RunOutcome, StepOutcome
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
from fact.core.settings import REPO_ROOT, Settings
from fact.core.types import RunInput, RunResult, StepResult, Task, WorkspaceHandle
from fact.worker.harnesses import HarnessRequest
from fact.worker.harnesses.claude_code import ClaudeCodeHarness
from fact.worker.runners import LocalRunner
from standard_env import RUNNER_QUEUE, WORKFLOW_QUEUE
from standard_harness import FakeActivities, workers
from standard_inputs import BRANCH, PR, REPO, run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import Client

sys.path.insert(0, str(REPO_ROOT / "factory" / ".fact" / "workflows"))
Onboard = importlib.import_module("onboard").Onboard

DIFF = "+name: widget\n"
NOTES = "- `test`: `npm test`, from `.github/workflows/ci.yml` (job `test`)"
CHOICES = {"task_source": "acme/widget", "runner_pool": "docker", "model": "opus"}


def _input() -> RunInput:
    task = Task(key="fact:_factory/onboard-widget", id="onboard-widget", title="Onboard widget", type="onboard")
    return run_input().model_copy(
        update={"project": FACTORY_PROJECT, "subject": "widget", "task": task, "home_repo": REPO}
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
        self.gates.append(spec)
        decision, note = self.decisions.get(spec.stage), ""
        if spec.stage == "review" and self.review_notes:
            decision, note = GateDecision.REJECT, self.review_notes.pop(0)
        if decision is not None and self.client is not None:
            data = CHOICES if spec.stage == "configure" else {}
            answer = GateAnswer(gate_id=spec.gate_id, decision=decision, note=note, data=data)
            await self.client.get_workflow_handle(activity.info().workflow_id).execute_update(ANSWER_GATE, answer)
        return f"step-{spec.gate_id}"


async def _run(onboarding: Onboarding, fakes: FakeActivities | None = None) -> tuple[RunResult, FakeActivities]:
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
        try:
            result = await handle.result()
        finally:
            await terminate_if_running(handle)
    return result, fakes


def _asked(onboarding: Onboarding) -> list[str]:
    """Return the gates a person answers in fact, without the change set's wait for review on GitHub."""
    return [g.stage for g in onboarding.gates if g.stage != "wait_for_review"]


def _home(state: HomeState, **update: object) -> Home:
    return Home(state=state, reason=f"the home is {state}", home=REPO, **update)


APPROVE = GateDecision.APPROVE
BOTH = {"configure": APPROVE, "review": APPROVE}


@pytest.mark.parametrize("state", [HomeState.NO_FACT, HomeState.EMPTY])
async def test_a_home_without_fact_gets_the_template_through_a_pr_then_is_activated(state: HomeState) -> None:
    onboarding = Onboarding(_home(state), decisions=BOTH)

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["configure", "review"]
    assert onboarding.gates[1].details["diff"] == DIFF
    [scaffold, _, shown] = onboarding.of(SCRIPT_STEP)
    assert scaffold.input["choices"]["model"] == "opus"  # the configure gate's answer
    assert shown.input["diff_only"]  # review shows the diff as the agents left it
    filled = state == HomeState.NO_FACT  # an empty repository has nothing to read
    assert [a.prompt_name for a in onboarding.of(AGENT_STEP)] == (["write"] if filled else [])
    assert onboarding.gates[1].details["notes"] == (NOTES if filled else "")
    assert onboarding.queues["check"] == RUNNER_QUEUE  # the check ran in the runner, not in a factory process
    assert len(onboarding.of(SEED_HOME)) == (1 if state == HomeState.EMPTY else 0)
    assert fakes.of(PREPARE_WORKSPACE)[0].shallow
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1
    [activated] = onboarding.of(ACTIVATE_PROJECT)
    assert (activated.project, activated.task_key) == ("widget", "fact:_factory/onboard-widget")
    assert {o.output_type for o in result.outputs} == {OutputType.CHANGE_SET, OutputType.PROJECT}


async def test_a_home_whose_fact_is_valid_is_activated_on_approval_without_a_pr() -> None:
    onboarding = Onboarding(_home(HomeState.FACT), diff="", decisions={"review": APPROVE})

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["review"]  # its `project.yaml` holds the choices
    assert fakes.of(OPEN_CHANGE_SET) == []
    assert len(onboarding.of(ACTIVATE_PROJECT)) == 1


async def test_an_open_onboarding_pr_is_waited_on_again_without_another() -> None:
    onboarding = Onboarding(_home(HomeState.PR_OPEN, pr=PR))

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == []
    assert onboarding.of(SCRIPT_STEP) == []  # nothing written again
    [opened] = fakes.of(OPEN_CHANGE_SET)  # GitHub's open PR on the task branch is reused, never a second one
    assert opened.branch == BRANCH
    assert len(onboarding.of(ACTIVATE_PROJECT)) == 1


@pytest.mark.parametrize("state", [HomeState.ARCHIVED, HomeState.REGISTERED])
async def test_an_archived_or_registered_home_ends_the_run_at_detect(state: HomeState) -> None:
    onboarding = Onboarding(_home(state))

    result, fakes = await _run(onboarding)

    assert (result.outcome, result.summary) == (RunOutcome.NEEDS_HUMAN, f"the home is {state}")
    assert fakes.of(PREPARE_WORKSPACE) == []
    assert onboarding.of(ACTIVATE_PROJECT) == []


async def test_a_closed_pr_ends_the_run_stopped() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions=BOTH)

    result, _ = await _run(onboarding, FakeActivities(gate_decisions=None, pr_state="closed"))

    assert result.outcome == RunOutcome.STOPPED
    assert onboarding.of(ACTIVATE_PROJECT) == []


async def test_a_rejected_review_ends_the_run_needs_human() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions={"configure": APPROVE, "review": GateDecision.REJECT})

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert fakes.of(OPEN_CHANGE_SET) == []


async def test_a_review_rejected_with_a_note_runs_write_again_with_it() -> None:
    note = "lint is `npm run lint`, not eslint directly"
    onboarding = Onboarding(_home(HomeState.NO_FACT), decisions=BOTH, review_notes=[note])

    result, fakes = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _asked(onboarding) == ["configure", "review", "review"]
    first, again = onboarding.of(AGENT_STEP)
    assert (first.prompt_name, again.prompt_name) == ("write", "write")
    assert note not in first.context
    assert note in again.context
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1


async def test_a_fact_dir_the_check_refuses_is_repaired_until_it_passes() -> None:
    onboarding = Onboarding(
        _home(HomeState.FACT, range_ok=False),
        diff="",
        check_outcomes=[StepOutcome.FAILED_ERROR, StepOutcome.FAILED_ERROR],
        decisions={"review": APPROVE},
    )

    result, _ = await _run(onboarding)

    assert result.outcome == RunOutcome.SUCCEEDED
    repairs = onboarding.of(AGENT_STEP)  # a person wrote this `.fact/`: no `write` session fills it in
    assert [(r.stage_id, r.prompt_name) for r in repairs] == [("write", "repair")] * 2
    assert "cannot import name 'Old'" in repairs[0].context  # the check's output
    assert [s.stage_id for s in onboarding.of(SCRIPT_STEP)] == ["scaffold", "check", "check", "check", "scaffold"]
    assert _asked(onboarding) == ["review"]


async def test_out_of_repairs_the_check_asks_at_the_needs_human_gate() -> None:
    onboarding = Onboarding(
        _home(HomeState.FACT), check_outcome=StepOutcome.FAILED_CHECKS, decisions={"needs_human": GateDecision.REJECT}
    )

    result, _ = await _run(onboarding)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert _asked(onboarding) == ["needs_human"]
    assert "after 3 fix sessions" in onboarding.gates[0].details["summary"]


async def test_the_agents_read_edit_and_run_git_but_have_no_general_shell() -> None:
    onboarding = Onboarding(_home(HomeState.NO_FACT), check_outcomes=[StepOutcome.FAILED_ERROR], decisions=BOTH)

    await _run(onboarding)

    sessions = onboarding.of(AGENT_STEP)
    assert {s.prompt_name for s in sessions} == {"write", "repair"}
    harness = ClaudeCodeHarness(LocalRunner(Settings()), ["claude"])
    for session in sessions:
        assert session.factory_prompts  # the factory's own prompts, never the repository's
        request = HarnessRequest(
            prompt="x",
            handle=WorkspaceHandle(run_id="r", root="/ws", task_queue=RUNNER_QUEUE),
            allowed_tools=session.allowed_tools,
        )
        argv = harness.build_argv(request)
        allowed = argv[argv.index("--allowedTools") + 1 :]
        assert "Bash(git:*)" in allowed
        assert "Bash" not in allowed  # git only, no general shell
        assert argv[argv.index("--permission-mode") + 1] == "dontAsk"  # nothing the rules do not allow runs
