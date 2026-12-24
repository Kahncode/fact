"""`Standard` and its pool slot: CI keeps it, a review wait gives it back, the rework and a restart wait for a grant."""

from datetime import UTC, datetime

from fact.core.activity_contract import AGENT_STEP, RECORD_RUN_SLOT, WAIT_FOR_CI, WAIT_FOR_REVIEW
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import SLOT_GRANTED
from fact.core.review_inputs import Comment
from fact.core.slot_grants import GrantedPool
from fact.core.types import RunResult, StepResult
from fact.sdk.slots import WAITING_FOR_SLOT
from gate_harness import until_status
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import run_input
from standard_variants import OnlyReviewed
from temporal_env import terminate_if_running, time_skipping_env

COMMENT = Comment(
    id=55, comment_type="review_comment", author="octo", body="Rename", created_at=datetime(2026, 11, 27, tzinfo=UTC)
)
REPLY = StepResult(
    outcome=StepOutcome.PASSED, outputs={"status": "done", "decision": "reply", "replies": [], "instructions": ""}
)


def _prompts(fakes: FakeActivities) -> list[str]:
    return [s.prompt_name for s in fakes.of(AGENT_STEP)]


async def test_a_review_gives_the_slot_back_and_changes_requested_wait_for_a_grant_across_a_worker_restart() -> None:
    fakes = FakeActivities(review_script=["changes_requested", "merged"], comments=[COMMENT], slot_free=False)
    fakes.review_reply = [REPLY]
    env = await time_skipping_env()
    async with workers(env.client, fakes, OnlyReviewed, cached=False):
        handle = await env.client.start_workflow(
            OnlyReviewed.run, run_input(), id="run-slot", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await until_status(handle, lambda s: s.waiting == WAITING_FOR_SLOT, idle=True)
        except BaseException:
            await terminate_if_running(handle)
            raise
    try:
        names = [n for n, _ in fakes.calls]
        before_review = names[: names.index(WAIT_FOR_REVIEW)]
        assert WAIT_FOR_CI in before_review
        assert RECORD_RUN_SLOT not in before_review[: before_review.index(WAIT_FOR_CI) + 1]  # CI keeps the slot
        assert [s.ask for s in fakes.of(RECORD_RUN_SLOT)] == [False, True]  # given back for review, asked again
        assert "review_reply" not in _prompts(fakes)  # its session waits for the grant

        await handle.signal(
            SLOT_GRANTED, GrantedPool(pool="local")
        )  # no worker runs: the grant waits in the workflow's history
        # a new worker, its cache empty, replays the run, its request included
        async with workers(env.client, fakes, OnlyReviewed):
            result = await handle.result()
    finally:
        await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert "review_reply" in _prompts(fakes)
    assert [s.ask for s in fakes.of(RECORD_RUN_SLOT)] == [False, True, False]  # the second review wait gives it back


async def test_a_restart_goes_on_with_a_grant_sent_before_it_asked_and_not_yet_on_its_row() -> None:
    fakes = FakeActivities(slot_free=False)  # its request reads the row before the grant is written there
    restart = run_input().model_copy(update={"starts_without_slot": True})
    env = await time_skipping_env()
    handle = await env.client.start_workflow(
        STANDARD.run, restart, id="run-early-grant", task_queue=WORKFLOW_QUEUE, result_type=RunResult
    )
    try:
        await handle.signal(
            SLOT_GRANTED, GrantedPool(pool="local")
        )  # no worker runs yet: it comes with the run's start
        async with workers(env.client, fakes, STANDARD):
            result = await handle.result()
    finally:
        await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
