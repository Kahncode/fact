"""
Scoring runs (`fact.sdk.Scorer`): the stock `diff_shape` and `code_quality` score recorded runs on the fakes.

A scoring run is a dry run of its scorer task: it reads its targets, puts the workspace at each one's result
(`checkout_result`), and writes the scores it found with its scorer's name and version (`record_scores`); a run it
gives no score stays unscored, so a later batch takes it again. It calls nothing external.
"""

import importlib
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import ModuleType

from fact.core.activity_contract import CHECKOUT_RESULT, READ_SCORE_TARGETS, RECORD_SCORES, STORE_RESULT
from fact.core.activity_specs import ACTIVITY_SPECS
from fact.core.dry_run import StoredResult, StoreResultInput
from fact.core.enums import OutputType, RunOutcome, StepOutcome
from fact.core.scorers import (
    SCORES_KEY,
    CheckedOut,
    CheckedOutRepo,
    CheckoutResultInput,
    ReadTargetsInput,
    RecordScoresInput,
    ScoreTarget,
    TargetResult,
)
from fact.core.step_inputs import AgentStepInput, ScriptStepInput
from fact.core.types import RunInput, RunResult, StepResult, Task
from standard_env import WORKFLOW_QUEUE, WORKFLOWS_DIR
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import REPO, run_input
from temporal_env import time_skipping_env
from temporalio import activity

SCORERS_DIR = WORKFLOWS_DIR.parent / "scorers"
EXTERNAL = {name for name, spec in ACTIVITY_SPECS.items() if spec.external}
HEAD, BASE = "a" * 40, "b" * 40
CHANGED, EMPTY = "run-changed", "run-empty"


def _load(name: str) -> ModuleType:
    """Import a stock scorer by name, so the workflow sandbox can import it again."""
    if str(SCORERS_DIR) not in sys.path:
        sys.path.insert(0, str(SCORERS_DIR))
    return importlib.import_module(name)


def _scoring(run_id: str, scorer: str) -> RunInput:
    run = run_input(run_id)
    repos = [repo.model_copy(update={"base_sha": BASE, "results": [HEAD, BASE]}) for repo in run.repos]
    task = Task(key=f"fact:acme/scorer-{scorer}", id=f"scorer-{scorer}", title=f"Scorer {scorer}")
    return run.model_copy(update={"dry": True, "repos": repos, "task": task, "scores_runs": [CHANGED, EMPTY]})


class _Scoring:
    """The scoring activities: two targets, one with a result and one without; each checkout and score recorded."""

    def __init__(self, fakes: FakeActivities) -> None:
        self.fakes = fakes
        self.checkouts: list[CheckoutResultInput] = []
        self.recorded: list[RecordScoresInput] = []
        self.scripts: list[ScriptStepInput] = []

    @activity.defn(name=READ_SCORE_TARGETS)
    async def read_score_targets(self, spec: ReadTargetsInput) -> list[ScoreTarget]:
        self.fakes.calls.append((READ_SCORE_TARGETS, spec))
        changed = [TargetResult(full_name=REPO, head=HEAD)]
        return [
            ScoreTarget(run_id=EMPTY, task_key="gh:acme/widget#2", workflow="standard", trigger="scheduler"),
            ScoreTarget(
                run_id=CHANGED, task_key="gh:acme/widget#1", workflow="standard", trigger="manual", results=changed
            ),
        ]  # out of order: the scorer reads them in its input's

    @activity.defn(name=CHECKOUT_RESULT)
    async def checkout_result(self, spec: CheckoutResultInput) -> CheckedOut:
        self.fakes.calls.append((CHECKOUT_RESULT, spec))
        self.checkouts.append(spec)
        head = next((r.head for r in spec.results if r.full_name == REPO), None)
        return CheckedOut(repos={REPO: CheckedOutRepo(path="/w/app", head=head, base=BASE if head else None)})

    @activity.defn(name=RECORD_SCORES)
    async def record_scores(self, spec: RecordScoresInput) -> None:
        self.fakes.calls.append((RECORD_SCORES, spec))
        self.recorded.append(spec)

    @activity.defn(name=STORE_RESULT)
    async def store_result(self, spec: StoreResultInput) -> StoredResult:
        self.fakes.calls.append((STORE_RESULT, spec))
        return StoredResult()

    @activity.defn(name="script_step")
    async def script_step(self, spec: ScriptStepInput) -> StepResult:
        self.fakes.calls.append(("script_step", spec))
        self.scripts.append(spec)
        changed = any(repo.get("head") == HEAD for repo in spec.input["repos"])
        shape = {"lines_changed": 12 if changed else 0, "files_touched": 2 if changed else 0, "lint_errors_added": 1}
        return StepResult(outcome=StepOutcome.PASSED, outputs={"result": shape})


class _Judge(FakeActivities):
    """The fake harness, whose `code_quality` judge answers a score and its reason."""

    @activity.defn(name="agent_step")
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if spec.prompt_name != "code_quality":
            return await super().agent_step(spec)
        self.calls.append(("agent_step", spec))
        return StepResult(outcome=StepOutcome.PASSED, summary="judged", outputs={"score": 0.75, "reason": "clean"})


@asynccontextmanager
async def _run(fakes: FakeActivities, scoring: _Scoring, cls: type, run: RunInput) -> AsyncIterator[RunResult]:
    real = [scoring.read_score_targets, scoring.checkout_result, scoring.record_scores, scoring.store_result]
    env = await time_skipping_env()
    async with workers(env.client, fakes, cls, [*real, scoring.script_step]):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            cls.run, run, id=run.run_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        yield await handle.result()


async def test_diff_shape_scores_each_run_at_its_result_with_its_name_and_version() -> None:
    fakes = FakeActivities()
    scoring = _Scoring(fakes)
    run = _scoring("run-score-shape", "diff_shape")
    async with _run(fakes, scoring, _load("diff_shape").DiffShape, run) as result:
        pass

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [c.target for c in scoring.checkouts] == [CHANGED, EMPTY]  # in the run's order, one checkout each
    (recorded,) = scoring.recorded
    assert (recorded.run_id, recorded.scorer) == (run.run_id, "diff_shape")
    values = {run_id: {v.name: v.value for v in found} for run_id, found in recorded.scores.items()}
    assert values == {
        CHANGED: {"lines_changed": 12, "files_touched": 2, "lint_errors_added": 1},
        EMPTY: {"lines_changed": 0, "files_touched": 0, "lint_errors_added": 1},
    }
    (output,) = [o for o in result.outputs if o.key == SCORES_KEY]
    assert output.output_type == OutputType.SCORES
    assert {name for name, _ in fakes.calls} & EXTERNAL == set()


async def test_code_quality_judges_a_run_with_a_result_and_leaves_one_without_unscored() -> None:
    fakes = _Judge()
    scoring = _Scoring(fakes)
    run = _scoring("run-score-quality", "code_quality")
    async with _run(fakes, scoring, _load("code_quality").CodeQuality, run) as result:
        pass

    assert result.outcome == RunOutcome.SUCCEEDED
    assert result.summary == "scored 1 of 2 runs"
    (recorded,) = scoring.recorded
    assert recorded.scorer == "code_quality"
    assert [(v.name, v.value, v.note) for v in recorded.scores[CHANGED]] == [("code_quality", 0.75, "clean")]
    assert EMPTY not in recorded.scores  # no result to judge: unscored, retaken by a later batch
    judged = [spec for name, spec in fakes.calls if name == "agent_step"]
    assert len(judged) == 1
    assert f"git diff {BASE} {HEAD}" in judged[0].context
    assert {name for name, _ in fakes.calls} & EXTERNAL == set()
