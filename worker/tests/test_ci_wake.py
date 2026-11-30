"""
A webhook wake during a `wait_for_ci` poll: a `check_suite` signal that arrives while the poll runs still counts.

The poll read 'pending' just before CI finished, and the signal came before the poll returned: the wait polls again
at once instead of sitting out `CI_FALLBACK_POLL` (on the time-skipping server, so the 60 s would be skipped, not
waited, and the poll times show which happened).
"""

from datetime import datetime

from fact.core.activity_contract import WAIT_FOR_CI, CIPoll, WaitForCIInput
from fact.core.enums import StepOutcome
from fact.core.gates import GITHUB_EVENT, GitHubEvent
from fact.core.types import RunResult, StepResult
from fact.sdk.pull_requests import CI_FALLBACK_POLL
from standard_env import WORKFLOW_QUEUE
from standard_harness import FakeActivities, workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from wake_workflows import PR, WaitsForCI


class GitHubCI:
    """`wait_for_ci` whose first poll reads 'pending' while the check suite completes; records each poll's time."""

    def __init__(self, env: WorkflowEnvironment) -> None:
        self.env = env
        self.polls: list[datetime] = []

    @activity.defn(name=WAIT_FOR_CI)
    async def wait_for_ci(self, spec: WaitForCIInput) -> CIPoll:
        self.polls.append(await self.env.get_current_time())
        if spec.poll > 1:
            return CIPoll(result=StepResult(outcome=StepOutcome.PASSED), done=True)
        # CI finishes and its delivery wakes the run while this poll, which read 'pending', is still running
        handle = self.env.client.get_workflow_handle(activity.info().workflow_id)
        await handle.signal(GITHUB_EVENT, GitHubEvent(repo="ACME/app", number=PR.number, event="check_suite"))
        return CIPoll()


async def test_a_check_suite_event_during_a_poll_cuts_the_next_sleep_short() -> None:
    env = await time_skipping_env()
    github = GitHubCI(env)
    run = run_input().model_copy(update={"webhooks": True})
    async with workers(env.client, FakeActivities(), WaitsForCI, real=[github.wait_for_ci]):
        handle = await env.client.start_workflow(
            WaitsForCI.run, run, id="run-ci-wake", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
        try:
            await handle.result()
        finally:
            await terminate_if_running(handle)

    first, second = github.polls  # pending, then passed
    assert second - first < CI_FALLBACK_POLL
