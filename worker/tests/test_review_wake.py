"""
A webhook wake: a `github_event` signal cuts `wait_for_review`'s retry backoff short, and it reads GitHub at once.

On the time-skipping server: the poll's backoff is 60 s, so a review read within seconds of the signal was read
because of it; without a signal (a lost delivery) the next 60 s poll still finds it.
"""

import asyncio
from datetime import datetime

from fact.core.activity_contract import RECORD_GATE_ANSWERED, WAIT_FOR_REVIEW
from fact.core.activity_specs import NOTHING_YET, REVIEW_POLL
from fact.core.gates import GITHUB_EVENT, GitHubEvent
from fact.core.review_inputs import ReviewEvent, WaitForReviewInput
from fact.core.types import RunResult
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory
from temporalio.testing import WorkflowEnvironment
from wake_workflows import PR, WaitsForReview


class GitHubReviews:
    """`wait_for_review` on a PR that gets an approval once `approved` is set; records each poll's server time."""

    def __init__(self, env: WorkflowEnvironment) -> None:
        self.env = env
        self.approved = False
        self.polls: list[datetime] = []

    @activity.defn(name=WAIT_FOR_REVIEW)
    async def wait_for_review(self, spec: WaitForReviewInput) -> list[ReviewEvent]:
        self.polls.append(await self.env.get_current_time())  # the skipped clock, as the workflow sees it
        if not self.approved:
            msg = "nothing yet"
            raise ApplicationError(msg, type=NOTHING_YET, category=ApplicationErrorCategory.BENIGN)
        return [
            ReviewEvent(
                pr=spec.prs[0], review_event_type="approved", review_id=9, reviewer="octo", commit_id=PR.head_sha
            )
        ]


BACKOFF_SEEN_WITHIN_S = 5  # real seconds for the first poll to fail and its retry to be pending


async def _in_backoff(handle: WorkflowHandle, github: GitHubReviews) -> None:
    """
    Wait (in real time: the server skips none outside `result()`) until the first poll failed and waits to retry.

    Only the describe shows the retry backoff, so it polls; a few seconds bound it so a hang fails here, not at 60 s.
    """
    async with asyncio.timeout(BACKOFF_SEEN_WITHIN_S):
        while True:
            pending = (await handle.describe()).raw_description.pending_activities
            if any(p.attempt > 1 for p in pending):
                assert len(github.polls) == 1  # its second attempt waits for the retry timer
                return
            await asyncio.sleep(0.05)


async def _review(*, signal: bool) -> tuple[GitHubReviews, FakeActivities]:
    fakes = FakeActivities()
    env = await time_skipping_env()
    github = GitHubReviews(env)
    run = run_input()
    async with workers(env.client, fakes, WaitsForReview, real=[github.wait_for_review]):
        handle = await env.client.start_workflow(
            WaitsForReview.run, run, id=f"run-wake-{signal}", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await _in_backoff(handle, github)
            github.approved = True  # the review is on GitHub now
            if signal:
                await handle.signal(GITHUB_EVENT, GitHubEvent(repo="ACME/app", number=PR.number, event="review"))
            await handle.result()
        finally:
            await terminate_if_running(handle)
    return github, fakes


async def test_a_review_event_wakes_the_wait_in_its_backoff_and_it_reads_the_review_at_once() -> None:
    github, fakes = await _review(signal=True)

    assert github.polls[-1] - github.polls[0] < REVIEW_POLL  # not the 60 s poll
    (answered,) = fakes.of(RECORD_GATE_ANSWERED)
    assert "approved" in answered.note


async def test_a_lost_delivery_is_read_by_the_next_poll() -> None:
    github, fakes = await _review(signal=False)

    assert REVIEW_POLL <= github.polls[-1] - github.polls[0] < 2 * REVIEW_POLL  # one 60 s backoff, never longer
    (answered,) = fakes.of(RECORD_GATE_ANSWERED)
    assert "approved" in answered.note
