"""
The SDK project workflows import: the decorator, the base class, the step types and the types they decide with.

It is the one module of fact a project workflow imports (`python -m fact.sdk.check` checks it).

```python
@workflow("standard")
class Standard(Workflow):
    harness = claude_code(model="opus")  # every agent step's, unless the step names its own
    implement = Agent("Implement", prompt="implement")
    checks = Checks(["lint", "test"], fix=implement, max_fixes=3)
    deploy = Script("Deploy preview", run=["uv", "run", ".fact/steps/deploy.py"], input=DeployIn, output=DeployOut)
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=2, on_green="merge")

    async def steps(self) -> None:
        await self.implement()
        await self.checks()
        preview = await self.deploy(DeployIn(env="dev"))  # a DeployOut
        await self.ship()
```
"""

from fact.core.change_set_inputs import ChangeSetFacts, PRDescription
from fact.core.classification import ClassifierAnswer, ClassifierInput, ClassifyRules
from fact.core.comparison_context import comparison_context
from fact.core.comparison_data import ComparisonData, ComparisonReport, ranking_problem
from fact.core.enums import RunOutcome, StepExecutor
from fact.core.experiment_context import analysis_context
from fact.core.experiment_stats import ExperimentData
from fact.core.experiments import Assignment, ExperimentReport
from fact.core.gates import GateDecision, ProposedAnswer
from fact.core.harness_spec import Harness, Secret
from fact.core.hooks import TaskInfo
from fact.core.notices import NotificationChat
from fact.core.payload_text import untrusted_block
from fact.core.proposal import ApplyResult, Proposal
from fact.core.results_endings import ResultsAnswer
from fact.core.types import RunResult
from fact.sdk.agent_results import AgentResult
from fact.sdk.base import FactWorkflow as Workflow
from fact.sdk.base import define as workflow
from fact.sdk.change_set_step import ChangeSet
from fact.sdk.checks import Checks
from fact.sdk.harnesses import claude_code, codex, harness, pi, secret
from fact.sdk.hooks import route
from fact.sdk.interactive import Interactive
from fact.sdk.redescribe import ChangeDescription
from fact.sdk.review import Review, review_context
from fact.sdk.run_machine import HarnessChooser, RunMachine, first_usable
from fact.sdk.runner_configuration import MissingSecretError, RefusedCredentialError, RunnerConfigurationError
from fact.sdk.scorers import Score, Scorer, Scores, scorer
from fact.sdk.script import Script
from fact.sdk.stages import Stage, StageGroup
from fact.sdk.steps import Agent

__all__ = [
    "Agent",
    "AgentResult",
    "ApplyResult",
    "Assignment",
    "ChangeDescription",
    "ChangeSet",
    "ChangeSetFacts",
    "Checks",
    "ClassifierAnswer",
    "ClassifierInput",
    "ClassifyRules",
    "ComparisonData",
    "ComparisonReport",
    "ExperimentData",
    "ExperimentReport",
    "GateDecision",
    "Harness",
    "HarnessChooser",
    "Interactive",
    "MissingSecretError",
    "NotificationChat",
    "PRDescription",
    "Proposal",
    "ProposedAnswer",
    "RefusedCredentialError",
    "ResultsAnswer",
    "Review",
    "RunMachine",
    "RunOutcome",
    "RunResult",
    "RunnerConfigurationError",
    "Score",
    "Scorer",
    "Scores",
    "Script",
    "Secret",
    "Stage",
    "StageGroup",
    "StepExecutor",
    "TaskInfo",
    "Workflow",
    "analysis_context",
    "claude_code",
    "codex",
    "comparison_context",
    "first_usable",
    "harness",
    "pi",
    "ranking_problem",
    "review_context",
    "route",
    "scorer",
    "secret",
    "untrusted_block",
    "workflow",
]
