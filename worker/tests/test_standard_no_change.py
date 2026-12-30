"""A run whose implement changed nothing (a design) checks, reviews and ships nothing, and still files its follow-ups."""

from fact.core.activity_contract import (
    FILE_FOLLOW_UPS,
    NOTIFY,
    OPEN_CHANGE_SET,
    PUSH_BRANCH,
    REPORT_STATUS,
    WORKSPACE_CHANGED,
)
from fact.core.enums import NotificationSeverity, NotificationType, OutputType, RunOutcome, StartedBy, StepOutcome
from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult
from fact.core.types import RunResult, StepResult
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, agent_sessions, checks, run_standard, workers
from standard_inputs import run_input
from temporal_env import time_skipping_env
from temporalio import activity

DESIGN = {"title": "docs(spec): how to do it", "body": "Options, and the one I recommend."}


class Filer:
    """`file_follow_ups`: records each call and creates a key per task."""

    def __init__(self) -> None:
        self.calls: list[FileFollowUpsInput] = []

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self.calls.append(spec)
        tasks = spec.proposal.create if spec.proposal is not None else []
        return FileFollowUpsResult(created={t.ref: f"gh:acme/widget#{i}" for i, t in enumerate(tasks)})


def _shipped_nothing(fakes: FakeActivities) -> None:
    assert [stage for stage, _, _ in agent_sessions(fakes)] == ["implement"]  # no review, address or learn
    assert checks(fakes) == []
    assert fakes.of(PUSH_BRANCH) == fakes.of(OPEN_CHANGE_SET) == []


async def test_a_run_without_a_change_files_its_follow_ups_and_succeeds() -> None:
    answer = {"status": "done", "summary": "designed", "follow_ups": [DESIGN]}
    fakes = FakeActivities(changed=False, implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, STANDARD, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            STANDARD.run, run_input(), id="run-no-change-design", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [o.output_type for o in result.outputs] == [OutputType.TASKS]  # no change set
    [spec] = filer.calls
    assert spec.proposal is not None
    [idea] = spec.proposal.create
    assert f"## {DESIGN['title']}\n\n{DESIGN['body']}" in idea.body
    _shipped_nothing(fakes)


async def test_a_run_without_a_change_or_follow_ups_has_nothing_to_do() -> None:
    fakes = FakeActivities(changed=False)

    result, _ = await run_standard(fakes, "run-no-change")

    assert (result.outcome, result.outputs, result.prs) == (RunOutcome.NOTHING_TO_DO, [], [])
    _shipped_nothing(fakes)


async def test_a_run_with_a_change_runs_every_step() -> None:
    fakes = FakeActivities(changed=True)

    result, _ = await run_standard(fakes, "run-with-change")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [stage for stage, _, _ in agent_sessions(fakes)] == [
        "implement",
        "review",
        "learn",
        "describe_change",
        "classify",
    ]
    assert [s.check for s in checks(fakes)] == ["lint", "test"]
    assert len(fakes.of(PUSH_BRANCH)) == len(fakes.of(OPEN_CHANGE_SET)) == 1
    assert len(fakes.of(WORKSPACE_CHANGED)) == 1  # asked once: a run keeps its change


async def test_an_implement_with_nothing_to_do_ends_the_run_so_with_its_reason_and_files_its_follow_ups() -> None:
    reason = "Already on main: `x()` exists and its test passes."
    answer = {"status": "nothing_to_do", "summary": "checked", "reason": reason, "follow_ups": [DESIGN]}
    passed = StepResult(outcome=StepOutcome.PASSED, summary=reason, outputs=answer)
    scheduled = run_input().model_copy(update={"started_by": StartedBy.SCHEDULER})  # told whoever started it
    fakes = FakeActivities(changed=False, implement_script=[passed])
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, STANDARD, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            STANDARD.run, scheduled, id="run-nothing-to-do", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )

    assert (result.outcome, result.summary) == (RunOutcome.NOTHING_TO_DO, reason)
    assert [o.output_type for o in result.outputs] == [OutputType.TASKS]  # its follow-ups, filed
    assert len(filer.calls) == 1
    _shipped_nothing(fakes)
    *_, ended = fakes.of(REPORT_STATUS)  # closes the task with the reason and what it filed
    assert (ended.event, ended.detail) == ("nothing_to_do", f"{reason}\n\nIt filed gh:acme/widget#0.")
    (told,) = fakes.of(NOTIFY)
    assert (told.notification_type, told.severity, told.body) == (
        NotificationType.STEP_NOTICE,
        NotificationSeverity.WARNING,
        reason,  # a person who disagrees reopens the task
    )
    assert told.title == f"{run_input().task.title}: nothing to change"
