"""
A planning commit waits for GitHub's rules alone, says each of its steps, and lands under the planner's subject.

The merge is polled until GitHub allows it; a webhook about the plan's PR cuts the wait short (on the time-skipping
server, so the 30 s would be skipped, not waited, and the poll times show which happened). The session's status
carries the action's steps while it runs, and the run's `action` output once it ended. A proposal with spec changes
and no commit subject is not complete: the planner is asked for it by itself, and Commit plan stays off until then.
"""

from datetime import datetime

import pytest
from fact.core.action_steps import ActionProgress, ActionStepState
from fact.core.activity_contract import MERGE_PLAN_PR, RECORD_OUTPUT
from fact.core.enums import OutputType, RunOutcome
from fact.core.gates import GITHUB_EVENT, STATUS, GitHubEvent, SessionActionType, WorkflowStatus
from fact.core.git_inputs import CheckpointResult
from fact.core.plan_inputs import MergePlanPRInput, MergePlanPRResult
from fact.core.types import RunResult
from fact.sdk.pull_requests import CI_POLL
from plan_env import PR, PROPOSAL, TITLE, Plan, Planner, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowUpdateFailedError
from temporalio.testing import WorkflowEnvironment

DECIDED = {**PROPOSAL, "decisions": ["Widgets live in Postgres"]}


class HeldPlanner(Planner):
    """The plan's PR held by a required check at the first poll, whose suite completes then; records each poll."""

    def __init__(self, env: WorkflowEnvironment, turns: list[dict]) -> None:
        super().__init__(turns, [])
        self.env = env
        self.polls: list[datetime] = []
        self.running: WorkflowStatus | None = None  # the status while the first poll runs

    @activity.defn(name=MERGE_PLAN_PR)
    async def merge_plan_pr(self, spec: MergePlanPRInput) -> MergePlanPRResult:
        self.polls.append(await self.env.get_current_time())
        self.merged.append(spec)
        if spec.poll > 1:
            return MergePlanPRResult(merged="squashed1")
        handle = self.env.client.get_workflow_handle(activity.info().workflow_id)
        self.running = await handle.query(STATUS, result_type=WorkflowStatus)
        await handle.signal(GITHUB_EVENT, GitHubEvent(repo=PR.repo.upper(), number=PR.number, event="check_suite"))
        return MergePlanPRResult(waiting="waiting for the required checks: ci")


async def test_a_commit_merges_once_github_allows_it_woken_by_a_webhook_and_says_each_step() -> None:
    env = await time_skipping_env()
    planner, fakes = (
        HeldPlanner(env, [{"reply": "Proposed.", "output": DECIDED, "plan_complete": True}]),
        FakeActivities(),
    )
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-wait")
        try:
            await _waiting(handle, 1)
            await _act(handle, SessionActionType.COMMIT)
            result: RunResult = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    first, second = planner.polls  # held, then merged at once after the webhook
    assert second - first < CI_POLL
    assert planner.running is not None
    assert planner.running.session is not None
    running = planner.running.session.action
    assert running is not None
    assert [(s.step_id, s.state) for s in running.steps] == [
        ("land", ActionStepState.PASSED),
        ("open_pr", ActionStepState.PASSED),
        ("merge", ActionStepState.RUNNING),
        ("tasks", ActionStepState.PENDING),
    ]
    assert running.steps[1].url == PR.url
    recorded = [o.output for o in fakes.of(RECORD_OUTPUT) if o.output.output_type == OutputType.ACTION]
    ended = ActionProgress.model_validate(recorded[-1].data)  # readable once the run ended
    assert ended.ended_at is not None
    assert ended.prs == [PR]
    assert {s.state for s in ended.steps} == {ActionStepState.PASSED}
    assert "gh:acme/widget#9" in (ended.steps[-1].result or "")
    merged = planner.merged[-1]
    assert merged.title == TITLE
    assert merged.message.split("\n\n") == [
        "- Widgets live in Postgres",
        PR.url,
        "Tasks:\n- creates feat(api): the widget route",
    ]


async def test_a_plan_changing_the_spec_without_a_subject_has_the_planner_asked_and_cannot_commit_until_it_answers() -> (
    None
):
    untitled = {k: v for k, v in PROPOSAL.items() if k != "commit_title"}
    turns = [
        {"reply": "Proposed.", "output": untitled, "plan_complete": True},
        {"reply": "Still complete.", "plan_complete": True},  # asked by fact, it gives no subject
        {"reply": "Titled.", "output": PROPOSAL, "plan_complete": True},
    ]
    planner, fakes = Planner(turns, []), FakeActivities()
    fakes.checkpoints = [CheckpointResult(work_files=1)]  # the first turn changed the spec
    env = await time_skipping_env()
    async with workers(env.client, fakes, Plan, real=planner.real()):
        handle = await _start(env, run_input(), "run-plan-untitled")
        try:
            asked = await _waiting(handle, 2)  # the opening turn, then fact's ask, with no message of the person's
            assert (asked.plan_complete, asked.can_commit) == (True, False)
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            assert "commit_title" in str(refused.value.cause)
            await _act(handle, SessionActionType.SEND, "Give it a subject")
            assert (await _waiting(handle, 3)).can_commit is True
            await _act(handle, SessionActionType.COMMIT)
            result = await handle.result()
        finally:
            await terminate_if_running(handle)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert "commit_title" in planner.turns[1].context
    assert planner.merged[-1].title == TITLE
