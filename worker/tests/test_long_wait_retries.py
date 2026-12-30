"""
A long wait's push that fails is retried on workflow timers for an hour (`fact.sdk.long_waits`).

One that recovers within the hour goes on, through a worker restart during the retries; one still
failing at the hour ends the run `failed`, naming what was not pushed, with the workspace never torn down.
A file over GitHub's size limit ends it without a retry.
"""

from fact.core.activity_contract import CHECKPOINT, PREPARE_WORKSPACE, TEARDOWN_WORKSPACE, WRITE_HANDOFF
from fact.core.enums import RunOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.types import RunResult
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import run_standard, workers
from standard_inputs import REPO, run_input
from standard_variants import OnlyWaits
from temporal_env import terminate_if_running, time_skipping_env

FAILED_PUSH = CheckpointResult(recorded=True, warning=f"warning: the checkpoint of {REPO} failed: connection reset")
ATTEMPTS_IN_AN_HOUR = 8  # at 0, then after 1, 2, 4, 8, 15, 15 and 15 minutes


def _wait_checkpoints(fakes: FakeActivities) -> int:
    return sum(1 for spec in fakes.of(CHECKPOINT) if spec.before_wait)


async def test_a_push_failing_for_an_hour_ends_the_run_failed_naming_what_was_not_pushed() -> None:
    fakes = FakeActivities(checkpoints=[FAILED_PUSH] * ATTEMPTS_IN_AN_HOUR)

    result, _ = await run_standard(fakes, "run-wait-push-fails", workflow_cls=OnlyWaits)

    assert result.outcome == RunOutcome.FAILED
    assert f"the checkpoint of {REPO} failed" in result.summary
    assert f"the checkpoint of {REPO} failed" in fakes.of(WRITE_HANDOFF)[-1].summary
    assert _wait_checkpoints(fakes) == ATTEMPTS_IN_AN_HOUR
    assert fakes.of(TEARDOWN_WORKSPACE) == []  # kept while retrying, and by the failed run
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1  # it never went past the wait


async def test_a_file_over_githubs_size_limit_ends_the_run_at_the_first_try() -> None:
    fakes = FakeActivities(checkpoints=[CheckpointResult(recorded=True, too_large=f"{REPO}: big.bin (120.00 MB)")])

    result, _ = await run_standard(fakes, "run-wait-push-too-large", workflow_cls=OnlyWaits)

    assert result.outcome == RunOutcome.FAILED
    assert "big.bin (120.00 MB)" in result.summary
    assert _wait_checkpoints(fakes) == 1


async def test_a_push_recovering_within_the_hour_goes_on_through_a_restarted_worker() -> None:
    fakes = FakeActivities(checkpoints=[FAILED_PUSH] * (ATTEMPTS_IN_AN_HOUR - 1))
    env = await time_skipping_env()
    async with workers(env.client, fakes, OnlyWaits, cached=False):  # no sticky queue to wait out once stopped
        handle = await env.client.start_workflow(
            OnlyWaits.run, run_input(), id="run-wait-push-recovers", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await until_status(handle, lambda s: (s.waiting or "").startswith("retrying in"), idle=True, timer=True)
        except BaseException:
            await terminate_if_running(handle)
            raise
    try:
        async with workers(env.client, fakes, OnlyWaits):  # a new worker replays the run, its retry loop included
            result = await handle.result()
    finally:
        await terminate_if_running(handle)

    assert result.outcome == RunOutcome.NOTHING_TO_DO  # it went on to its end, which has no PR
    assert _wait_checkpoints(fakes) == ATTEMPTS_IN_AN_HOUR
    names = [n for n, _ in fakes.calls]
    pushed = len(names) - names[::-1].index(CHECKPOINT)
    after = names[pushed:]  # pushed at last: the wait held no workspace, and the run went on in a fresh one
    assert after.index(TEARDOWN_WORKSPACE) < after.index(PREPARE_WORKSPACE)
