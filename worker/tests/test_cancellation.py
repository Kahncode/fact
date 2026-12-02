"""A cancelled step is `stopped` only when a person stopped the run; any other cause fails it and says which."""

import asyncio

import pytest
from fact.core.enums import StepOutcome
from fact.worker.cancellation import Cancelled, cancellation
from temporalio.activity import ActivityCancellationDetails
from temporalio.testing import ActivityEnvironment


async def cancelled_with(details: ActivityCancellationDetails) -> Cancelled:
    started = asyncio.Event()

    async def activity_body() -> Cancelled:
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            return cancellation(RuntimeError("boom"))
        raise AssertionError

    env = ActivityEnvironment()
    task = asyncio.create_task(env.run(activity_body))
    await started.wait()
    env.cancel(details)
    return await task


@pytest.mark.parametrize(
    ("flag", "outcome", "words"),
    [
        ("cancel_requested", StepOutcome.STOPPED, "the run was stopped"),
        ("worker_shutdown", StepOutcome.FAILED_ERROR, "shutting down"),
        ("timed_out", StepOutcome.FAILED_ERROR, "timed out"),
        ("paused", StepOutcome.FAILED_ERROR, "paused"),
        ("reset", StepOutcome.FAILED_ERROR, "reset"),
        ("not_found", StepOutcome.FAILED_ERROR, "no longer knows"),
    ],
)
async def test_the_cause_decides_the_outcome(flag: str, outcome: StepOutcome, words: str) -> None:
    got = await cancelled_with(ActivityCancellationDetails(**{flag: True}))
    assert got.outcome == outcome
    assert words in got.message
    assert f"{flag}=True" in got.detail
    assert "exception: RuntimeError('boom')" in got.detail


async def test_a_shutdown_during_a_stop_is_an_interruption_not_a_stop() -> None:
    got = await cancelled_with(ActivityCancellationDetails(cancel_requested=True, worker_shutdown=True))
    assert got.outcome == StepOutcome.FAILED_ERROR


async def test_no_reason_fails_the_step() -> None:
    got = await cancelled_with(ActivityCancellationDetails())
    assert got.outcome == StepOutcome.FAILED_ERROR
    assert "no reason" in got.message


def test_outside_an_activity_there_is_no_reason() -> None:
    assert cancellation().outcome == StepOutcome.FAILED_ERROR
