"""fact's `report` workflow (`.fact/workflows/report.py`): one read-only agent step, its proposal applied at once."""

from fact.core.activity_contract import (
    AGENT_STEP,
    APPLY_PROPOSAL,
    CHECKPOINT,
    NOTIFY,
    PREPARE_WORKSPACE,
    RECORD_STEP_OUTCOME,
)
from fact.core.enums import NotificationType, RunOutcome, StepOutcome
from fact.core.proposal import ApplyProposalInput, ApplyResult
from fact.core.step_inputs import AgentStepInput
from fact.core.types import RunResult, StepResult
from standard_env import WORKFLOW_QUEUE, load_workflow_module
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio import activity

Report = load_workflow_module("report").Report

FOUND = {"create": [{"ref": "dead", "title": "chore(sdk): drop the unused types module", "ready": True}], "edit": []}
OVERREACH = {
    "create": [
        {"ref": "a", "title": "fix: a", "ready": True},
        {"ref": "b", "title": "fix: b", "parent": "a", "depends_on": ["a", "gh:other/repo#7"]},
        {"ref": "c", "title": "fix: c", "parent": "gh:other/repo#8"},
    ],
    "edit": [{"key": "gh:acme/widget#1", "add_labels": ["bug"], "ready": True}],
    "close": [{"key": "gh:acme/widget#2", "action": "drop", "reason": "Not worth it."}],
}
CLEAN = {"create": [], "edit": []}
NAME = run_input().task.title


class Reporter:
    """The fake harness's answer and the task source's Apply."""

    def __init__(self, answer: dict[str, object]) -> None:
        self.answer = answer
        self.steps: list[AgentStepInput] = []
        self.applied: list[ApplyProposalInput] = []

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        self.steps.append(spec)
        outputs = {"status": "done", "summary": "the report", **self.answer}
        return StepResult(outcome=StepOutcome.PASSED, summary="the report", outputs=outputs, step_id="step-report")

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        self.applied.append(spec)
        created = {t.ref: f"gh:acme/widget#{i}" for i, t in enumerate(spec.proposal.create, 9)}
        return ApplyResult(created=created, edited=[e.key for e in spec.proposal.edit])


async def _run(reporter: Reporter, run_id: str) -> tuple[RunResult, FakeActivities]:
    fakes = FakeActivities()
    env = await time_skipping_env()
    async with workers(env.client, fakes, Report, real=[reporter.agent_step, reporter.apply_proposal]):
        result = await env.client.execute_workflow(
            Report.run, run_input(), id=run_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
    return result, fakes


async def test_report_files_its_findings_planned_never_ready() -> None:
    reporter = Reporter(FOUND)
    result, fakes = await _run(reporter, "run-report-found")

    assert result.outcome == RunOutcome.SUCCEEDED  # the Apply's tasks are its output
    assert [o.data["created"] for o in result.outputs] == [{"dead": "gh:acme/widget#9"}]
    [step] = fakes.of(RECORD_STEP_OUTCOME)
    assert (step.step_id, step.outcome) == ("step-report", None)  # the report step keeps its outcome
    assert step.outputs["tasks"] == {"created": ["gh:acme/widget#9"], "edited": [], "closed": []}
    assert step.outputs["summary"] == "the report"  # next to what it already recorded
    [applied] = reporter.applied
    assert [t.ready for t in applied.proposal.create] == [False]  # a finding never starts by itself
    (told,) = fakes.of(NOTIFY)  # one for the report, none per task
    assert (told.notification_type, told.title) == (NotificationType.STEP_NOTICE, f"{NAME}: 1 task to review")
    assert told.body == "the report\n\n- gh:acme/widget#9 chore(sdk): drop the unused types module"
    assert told.chat.label == "Plan this task"
    assert [s.prompt_name for s in reporter.steps] == ["report"]
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1
    assert not fakes.of(CHECKPOINT)  # it only reads


async def test_a_report_only_files_tasks_and_only_ties_them_to_each_other() -> None:
    reporter = Reporter(OVERREACH)
    result, fakes = await _run(reporter, "run-report-overreach")

    assert result.outcome == RunOutcome.SUCCEEDED
    [applied] = reporter.applied
    assert applied.proposal.edit == []  # an injected agent cannot edit or ready another task
    assert applied.proposal.close == []  # nor close one
    a, b, c = applied.proposal.create
    assert (a.ready, b.parent, b.depends_on, c.parent) == (False, "a", ["a"], None)  # no reference outside the proposal
    (told,) = fakes.of(NOTIFY)
    assert (told.title, told.chat.label) == (f"{NAME}: 3 tasks to review", "Plan these tasks")
    assert told.chat.message == (  # the person's own words to a chat: keys alone, no title or summary of the agent's
        "Go through these tasks a report filed with me, and plan the ones worth doing: "
        "gh:acme/widget#9, gh:acme/widget#10, gh:acme/widget#11."
    )


async def test_a_report_with_no_finding_still_succeeds() -> None:
    reporter = Reporter(CLEAN)
    result, fakes = await _run(reporter, "run-report-clean")

    assert result.outcome == RunOutcome.SUCCEEDED  # not `nothing_to_do`: that would hold the scheduled task
    assert [t for a in reporter.applied for t in a.proposal.create] == []
    assert not fakes.of(RECORD_STEP_OUTCOME)  # the step filed nothing: no `tasks` on it
    (told,) = fakes.of(NOTIFY)  # silence would look like a report that never ran
    assert (told.title, told.body, told.chat) == (f"{NAME}: nothing worth a task", "the report", None)


def test_a_report_never_waits_for_a_person() -> None:
    stages = [stage["id"] for stage in Report.manifest()]

    assert stages == ["prepare", "checkpoint", "report"]  # no `needs_human` gate, no `answer` session
