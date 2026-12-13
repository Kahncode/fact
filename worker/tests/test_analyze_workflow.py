"""The factory's `analyze` workflow (`factory/.fact/workflows/analyze.py`) on fake activities: its report output."""

import importlib
import sys

from experiment_workflows import ExperimentFakes
from fact.core.activity_contract import AGENT_STEP, RECORD_OUTPUT
from fact.core.enums import OutputType, RunOutcome, StepOutcome
from fact.core.experiment_stats import ArmSummary, ExperimentData, TranscriptSample
from fact.core.experiments import REPORT_KEY
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.settings import REPO_ROOT
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import time_skipping_env
from temporalio import activity

sys.path.insert(0, str(REPO_ROOT / "factory" / ".fact" / "workflows"))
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
    """The analysis session: it answers `ANSWER`."""

    def __init__(self) -> None:
        self.sessions: list[AgentStepInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.sessions.append(spec)
        return StepResult(outcome=StepOutcome.PASSED, summary=ANSWER["summary"], outputs=ANSWER)


def _input() -> RunInput:
    task = Task(
        key="fact:_factory/analyze-acme-greeting", id="analyze-acme-greeting", title="Analyze greeting", body=""
    )
    return run_input().model_copy(
        update={"project": FACTORY_PROJECT, "subject": "acme", "task": task, "home_repo": REPO}
    )


async def test_analyze_reads_the_experiment_and_records_the_agents_report() -> None:
    fakes, experiments, agent = FakeActivities(), ExperimentFakes(DATA), Agent()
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
