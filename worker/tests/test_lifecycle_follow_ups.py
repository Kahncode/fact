"""The framework's `follow_ups` step: what a run's agents left for later, filed once at its end, never ready."""

from fact.core.activity_contract import FILE_FOLLOW_UPS, FileFollowUpsInput, FileFollowUpsResult
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.types import RunResult, StepResult
from lifecycle_workflows import LeavesFollowUps
from standard_env import WORKFLOW_QUEUE
from standard_harness import FakeActivities, workers
from standard_inputs import RUN_URL, run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.exceptions import ApplicationError

FOLLOW_UPS = [
    {"title": "refactor(sdk): the proper fix", "body": "Replace `x()`.", "status": "planned", "labels": ["type:chore"]},
    {"title": "Ship it now", "body": "Start at once.", "status": "ready"},  # refused, never downgraded
    *({"title": f"Idea {i}", "body": "Maybe."} for i in range(1, 6)),  # status left out: an idea
    {"title": "refactor(sdk):  the PROPER fix", "body": "Again."},  # the same title: kept once
]


class Filer:
    """`file_follow_ups`: records each call, creates a key per task, or fails with `fail`."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[FileFollowUpsInput] = []
        self.fail = fail

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self.calls.append(spec)
        if self.fail is not None:
            raise self.fail
        return FileFollowUpsResult(created={t.ref: f"gh:acme/widget#{i}" for i, t in enumerate(spec.proposal.create)})


async def _run(filer: Filer) -> RunResult:
    answer = {"status": "done", "summary": "done", "follow_ups": FOLLOW_UPS}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUps, real=[filer.file_follow_ups]):
        return await env.client.execute_workflow(
            LeavesFollowUps.run, run_input(), id="run-follow-ups", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )


async def test_a_run_that_only_left_follow_ups_files_five_never_ready_and_succeeds() -> None:
    filer = Filer()

    result = await _run(filer)

    assert result.outcome == RunOutcome.SUCCEEDED  # its follow-ups are its `tasks` output
    [tasks] = result.outputs
    assert tasks.data["created"] == {f"follow-up-{i}": f"gh:acme/widget#{i - 1}" for i in range(1, 6)}
    [spec] = filer.calls  # once per run
    created = spec.proposal.create
    assert [(t.title, t.ready, t.idea) for t in created] == [
        ("refactor(sdk): the proper fix", False, False),  # planned
        *((f"Idea {i}", False, True) for i in range(1, 5)),
    ]
    assert created[0].labels == ["type:chore"]
    assert created[0].body.startswith("Replace `x()`.")
    assert RUN_URL in created[0].body
    assert spec.not_created == ["Idea 5"]
    [rejected] = spec.rejected
    assert rejected.startswith("Ship it now")


async def test_a_failure_to_file_leaves_the_outcome_as_it_was() -> None:
    result = await _run(Filer(fail=ApplicationError("GitHub is down", non_retryable=True)))

    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])
