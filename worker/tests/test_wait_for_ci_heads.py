"""`wait_for_ci` reading the PR: a conflict with its base at once, a stale answer about an older head, a foreign head."""

# ruff: noqa: F811 - the tests take the fixtures imported from wait_for_ci_env by name
from datetime import UTC, datetime

import httpx
import pytest
from fact.core.activity_contract import WaitForCIInput
from fact.core.enums import StepOutcome
from fact.worker.reporting import StepReporter
from fact.worker.run_scope import acting
from run_scoped_github import RUN
from temporalio.testing import ActivityEnvironment
from wait_for_ci_env import (
    CHECK_RUNS,
    FOREIGN,
    PR,
    REPO,
    SHA,
    FakeGitHub,
    _activities,
    _run,
    _wait,
    reporter,  # noqa: F401 - fixture
)


async def test_a_conflicting_pr_is_a_conflict_at_once_not_green(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[]], mergeable_state="dirty")
    result = await _wait(_activities(fake, reporter), run_id)  # the default 5 min grace

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert result.outputs == {"checks": 0, "conflict": True}
    assert "conflicts with its base branch" in result.summary
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == 1  # at the first poll, not after the grace


async def test_a_transient_error_reading_the_pr_only_skips_a_poll(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[]], mergeable_state="dirty", pull_failures=1)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outputs == {"checks": 0, "conflict": True}
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == 2  # noqa: PLR2004 - polled again after the failed read


async def test_a_stale_answer_about_the_previous_head_is_not_a_conflict(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[]], mergeable_state="dirty", pull_head="0" * 40)  # GitHub has not seen the push yet
    result = await _wait(_activities(fake, reporter), run_id, no_checks_grace_s=0)

    assert result.outcome == StepOutcome.PASSED  # no conflict known for this head, and no CI: nothing to wait for
    assert fake.pull_reads == 1  # one read per poll: the poll is the retry


@pytest.mark.parametrize("conclusion", ["success", "failure"])
async def test_a_head_the_run_did_not_push_ends_the_wait_needs_human_green_or_red(
    reporter: StepReporter, client: httpx.AsyncClient, run_id: str, conclusion: str
) -> None:
    fake = FakeGitHub(polls=[[_run("test", "completed", conclusion)]], pull_head=FOREIGN)
    spec = WaitForCIInput(
        run_id=run_id, stage_id="wait_for_ci", attempt=1, pr=PR, started_at=datetime.now(UTC), own_heads=[SHA]
    )

    with acting(RUN):
        polled = await ActivityEnvironment().run(_activities(fake, reporter).wait_for_ci, spec)

    assert polled.head is not None
    assert (polled.head.sha, polled.head.branch, polled.head.author) == (FOREIGN, "fact/gh-7", "maintainer")
    assert polled.result is not None
    assert polled.result.outcome == StepOutcome.NEEDS_HUMAN
    assert "taken over" in polled.result.summary
    assert f"gh.test{CHECK_RUNS}" not in fake.seen  # CI on a commit fact did not push is not read
    (step,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert step["outcome"] == "needs_human"


async def test_a_head_the_run_pushed_reads_ci_as_before(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[_run("test", "completed", "success")]])
    result = await _wait(_activities(fake, reporter), run_id, own_heads=[SHA])

    assert result.outcome == StepOutcome.PASSED
    assert f"gh.test/repos/{REPO}/commits/{SHA}" not in fake.seen  # an own head's author is never read
