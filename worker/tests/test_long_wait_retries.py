"""
A long wait's push that fails is retried on workflow timers for an hour (`fact.sdk.long_waits`).

One that recovers within the hour goes on, through a worker restart during the retries; one still
failing at the hour ends the run `failed`, naming what was not pushed, with the workspace never torn down.
"""

from fact.core.activity_contract import CHECKPOINT, TEARDOWN_WORKSPACE, WAIT_FOR_ANSWER, WRITE_HANDOFF
from fact.core.enums import RunOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.review_inputs import Comment
from fact.core.types import RunResult
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, run_standard, workers
from standard_inputs import REPO, issue_run_input
from standard_question_fakes import answer, blocked
from temporal_env import terminate_if_running, time_skipping_env
from test_standard_questions import AT

FAILED_PUSH = CheckpointResult(recorded=True, warning=f"warning: the checkpoint of {REPO} failed: connection reset")
ATTEMPTS_IN_AN_HOUR = 8  # at 0, then after 1, 2, 4, 8, 15, 15 and 15 minutes


def _fakes(failures: int) -> FakeActivities:
    thread = [Comment(id=41, comment_type="comment", author="octo", body="@sofact-dev v2", created_at=AT)]
    return FakeActivities(
        implement_script=[blocked("v1 or v2?")],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions="v2")],
        gate_decisions=None,
        checkpoints=[FAILED_PUSH] * failures,
    )


def _wait_checkpoints(fakes: FakeActivities) -> int:
    return sum(1 for spec in fakes.of(CHECKPOINT) if spec.before_wait)


async def test_a_push_failing_for_an_hour_ends_the_run_failed_naming_what_was_not_pushed() -> None:
    fakes = _fakes(failures=ATTEMPTS_IN_AN_HOUR)

    result, _ = await run_standard(fakes, "run-wait-push-fails", issue_run_input())

    assert result.outcome == RunOutcome.FAILED
    assert f"the checkpoint of {REPO} failed" in result.summary
    assert f"the checkpoint of {REPO} failed" in fakes.of(WRITE_HANDOFF)[-1].summary
    assert _wait_checkpoints(fakes) == ATTEMPTS_IN_AN_HOUR
    assert fakes.of(TEARDOWN_WORKSPACE) == []  # kept while retrying, and by the failed run
    assert fakes.of(WAIT_FOR_ANSWER) == []  # it never waited on a person with its workspace


async def test_a_push_recovering_within_the_hour_goes_on_through_a_restarted_worker() -> None:
    fakes = _fakes(failures=ATTEMPTS_IN_AN_HOUR - 1)
    env = await time_skipping_env()
    async with workers(env.client, fakes, STANDARD, cached=False):  # no sticky queue to wait out once stopped
        handle = await env.client.start_workflow(
            STANDARD.run,
            issue_run_input(),
            id="run-wait-push-recovers",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        try:
            await until_status(handle, lambda s: (s.waiting or "").startswith("retrying in"), idle=True, timer=True)
        except BaseException:
            await terminate_if_running(handle)
            raise
    try:
        async with workers(env.client, fakes, STANDARD):  # a new worker replays the run, its retry loop included
            result = await handle.result()
    finally:
        await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _wait_checkpoints(fakes) == ATTEMPTS_IN_AN_HOUR
    assert fakes.of(TEARDOWN_WORKSPACE)  # pushed at last: the wait held no workspace
