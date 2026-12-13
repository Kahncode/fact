"""`wait_for_ci` and a job waiting for a deployment approval: never held on nor pending; a rejection fails."""

# ruff: noqa: F811 - the tests take the fixtures imported from wait_for_ci_env by name
from fact.core.enums import StepOutcome
from fact.worker.reporting import StepReporter
from wait_for_ci_env import (
    REPO,
    FakeGitHub,
    _activities,
    _run,
    _wait,
    reporter,  # noqa: F401 - fixture
)

PLAN_JOB = {"run_id": 9, "html_url": f"https://github.com/{REPO}/actions/runs/9/job/7", "steps": []}
RUN_URL = f"https://github.com/{REPO}/actions/runs/9"


async def test_a_job_waiting_for_an_environment_approval_does_not_hold_ci(reporter: StepReporter, run_id: str) -> None:
    runs = [_run("ci-ok", "completed", "success"), _run("plan", "waiting", job_id=7)]
    pending = {9: [{"environment": {"name": "railway-plan"}, "wait_timer": 0}]}
    fake = FakeGitHub(polls=[runs], jobs={7: PLAN_JOB}, pending=pending)
    # an hour per poll: had the waiting job counted as running, the wait would end timed out
    result = await _wait(_activities(fake, reporter), run_id, poll_s=3600.0, timeout_s=3600.0)

    assert result.outcome == StepOutcome.PASSED
    assert "timed_out" not in result.outputs
    assert result.outputs["awaiting_approval"] == [{"check": "plan", "environment": "railway-plan", "url": RUN_URL}]
    assert "plan (railway-plan)" in result.summary


async def test_an_approval_wait_is_never_pending_on_a_timeout(reporter: StepReporter, run_id: str) -> None:
    runs = [_run("test", "in_progress"), _run("plan", "waiting", job_id=7)]
    fake = FakeGitHub(polls=[runs], jobs={7: PLAN_JOB}, pending={9: [{"environment": {"name": "railway-plan"}}]})
    result = await _wait(_activities(fake, reporter), run_id, timeout_s=0)

    assert result.outputs["pending"] == ["test"]
    assert result.outputs["awaiting_approval"][0]["environment"] == "railway-plan"


async def test_a_waiting_job_without_a_pending_deployment_is_still_running(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[_run("plan", "waiting", job_id=7)]], jobs={7: PLAN_JOB}, pending={9: []})
    result = await _wait(_activities(fake, reporter), run_id, timeout_s=0)

    assert result.outputs == {"timed_out": True, "pending": ["plan"]}


async def test_a_rejected_deployment_is_a_failed_check_naming_who(reporter: StepReporter, run_id: str) -> None:
    runs = [_run("ci-ok", "completed", "success"), _run("plan", "completed", "failure", job_id=7)]
    rejected = {"state": "rejected", "environments": [{"name": "railway-plan"}], "user": {"login": "owner"}}
    fake = FakeGitHub(polls=[runs], jobs={7: PLAN_JOB}, approvals={9: [{**rejected, "comment": "not this one"}]})
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    (failure,) = result.outputs["failures"]
    assert failure["rejected"] == "the deployment to `railway-plan` was rejected by @owner: not this one"
    assert "plan (the deployment to `railway-plan` was rejected by @owner" in result.summary
