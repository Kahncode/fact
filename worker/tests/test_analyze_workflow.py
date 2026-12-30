"""fact's built-in `analyze` workflow (`builtin/.fact/workflows/analyze.py`) on fake activities: its report output."""

import importlib
import sys
from typing import Any

import pytest
from experiment_workflows import ComparisonFakes, ExperimentFakes
from fact.core.activity_contract import AGENT_STEP, NOTIFY, RECORD_OUTPUT
from fact.core.comparison_data import ComparisonData
from fact.core.enums import OutputType, RunOutcome, StartedBy, StepOutcome
from fact.core.experiment_stats import ArmSummary, ExperimentData, TranscriptSample
from fact.core.experiments import REPORT_KEY
from fact.core.settings import REPO_ROOT
from fact.core.setups import Setup, named
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import time_skipping_env
from temporalio import activity

sys.path.insert(0, str(REPO_ROOT / "builtin" / ".fact" / "workflows"))
Analyze = importlib.import_module("analyze").Analyze

ANSWER = {
    "status": "done",
    "summary": "formal greetings pass more often",
    "recommendation": "ship",
    "confidence": "directional",
    "report": "## Greeting\n\nformal: 12 runs ...",
}
DATA = ExperimentData(
    project="acme",
    experiment="greeting",
    description="Does a formal greeting help?",
    variants={"formal": 0.5},
    arms=[ArmSummary(variant="default", runs=10), ArmSummary(variant="formal", runs=12)],
    transcripts=[TranscriptSample(run_id="r-1", variant="formal", stage_id="implement", text="Good morning.")],
)


class Agent:
    """The analysis sessions: each answers the next of `answers`."""

    def __init__(self, *answers: dict[str, Any]) -> None:
        self.answers = list(answers)
        self.sessions: list[AgentStepInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.sessions.append(spec)
        answer = self.answers.pop(0)
        return StepResult(outcome=StepOutcome.PASSED, summary=answer["summary"], outputs=answer)


def _input(name: str = "analyze-greeting") -> RunInput:
    task = Task(key=f"fact:acme/{name}", id=name, title="Analyze", body="")
    return run_input().model_copy(update={"project": "acme", "built_in": True, "task": task, "home_repo": REPO})


async def test_analyze_reads_the_experiment_and_records_the_agents_report() -> None:
    fakes, experiments, agent = FakeActivities(), ExperimentFakes(DATA), Agent(ANSWER)
    env = await time_skipping_env()
    async with workers(env.client, fakes, Analyze, real=[agent.agent_step, experiments.read_experiment]):
        result = await env.client.execute_workflow(
            Analyze.run, _input(), id="run-analyze", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [r.run_id for r in experiments.reads] == ["run-1"]
    (session,) = agent.sessions
    assert session.prompt_name == "analyze"
    assert "Does a formal greeting help?" in session.context
    assert "Good morning." in session.context  # the sampled transcript, as untrusted data
    reports = [o.output for o in fakes.of(RECORD_OUTPUT) if o.output.key == REPORT_KEY]
    assert [(r.output_type, r.state) for r in reports] == [(OutputType.REPORT, "ship")]
    assert reports[0].data["report"] == ANSWER["report"]
    assert reports[0].data["confidence"] == "directional"
    (told,) = fakes.of(NOTIFY)
    assert (told.title, told.body) == ("Experiment greeting: ship it", ANSWER["summary"])


COMPARISON = ComparisonData(
    project="acme",
    comparison=3,
    experiment="greeting",
    setups=named([Setup(variant=each, pool="acme/local") for each in ("default", "formal")]),
    reference="default",
    ending="finished",
    runs_each=3,
)


def _ranked(*setups: str) -> dict[str, Any]:
    return {
        "status": "done",
        "summary": "formal passes more often",
        "next_step": "try_live",
        "best_setup": setups[0],
        "ranking": [{"setup": each, "reason": "as its runs show"} for each in setups],
        "report": "## Greeting",
    }


@pytest.mark.parametrize(
    ("answers", "outcome", "recorded"),
    [
        ([_ranked("formal", "default")], RunOutcome.SUCCEEDED, ["try_live"]),
        ([_ranked("formal"), _ranked("formal", "default")], RunOutcome.SUCCEEDED, ["try_live"]),
        ([_ranked("formal"), _ranked("formal")], RunOutcome.FAILED, []),
    ],
)
async def test_a_comparisons_report_is_recorded_only_once_it_ranks_every_setup(
    answers: list[dict[str, Any]], outcome: RunOutcome, recorded: list[str]
) -> None:
    fakes, comparison, agent = FakeActivities(), ComparisonFakes(COMPARISON), Agent(*answers)
    env = await time_skipping_env()
    async with workers(env.client, fakes, Analyze, real=[agent.agent_step, comparison.read_comparison]):
        result = await env.client.execute_workflow(
            Analyze.run,
            _input("analyze-comparison.3").model_copy(update={"started_by": StartedBy.SCHEDULER}),
            id=f"run-analyze-comparison-{len(answers)}-{outcome}",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert result.outcome == outcome
    assert {session.prompt_name for session in agent.sessions} == {"analyze_comparison"}
    assert len(agent.sessions) == len(answers)
    assert [o.output.state for o in fakes.of(RECORD_OUTPUT) if o.output.key == REPORT_KEY] == recorded
    told = [n.title for n in fakes.of(NOTIFY) if n.notification_type == "step_notice"]
    assert told == ["Comparison 3 of greeting: formal came first, try it on live runs"] * len(recorded)
