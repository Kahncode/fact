"""wait_for_ci against a mocked GitHub API, reporting to the real API app: pending then green, failures with logs."""

# ruff: noqa: F811 - the tests take the fixtures imported from wait_for_ci_env by name

import httpx
import pytest
from fact.core.enums import StepOutcome
from fact.core.github import GitHubError, github_client
from fact.worker.activities.ci import EXCERPT_BYTES, CIActivities
from fact.worker.merge_rules import read_rules
from fact.worker.reporting import StepReporter
from run_scoped_github import FakeApi, run_scoped
from temporalio.exceptions import ApplicationError
from wait_for_ci_env import (
    CHECK_RUNS,
    PULL,
    REPO,
    SHA,
    SONAR_APP,
    TOKEN,
    TRANSIENT,
    UNCHANGED_POLLS,
    FakeGitHub,
    _activities,
    _run,
    _wait,
    reporter,  # noqa: F401 - fixture
)


async def test_pending_then_success(reporter: StepReporter, client: httpx.AsyncClient, run_id: str) -> None:
    polls = [
        [_run("lint", "queued")],
        [_run("lint", "completed", "success"), _run("test", "in_progress", job_id=2)],
        [_run("lint", "completed", "success"), _run("test", "completed", "skipped", job_id=2)],
    ]
    statuses = [{"context": "ci/other", "state": "success", "target_url": "https://ci.test/1"}]
    rules = [{"type": "pull_request", "parameters": {"required_approving_review_count": 1}}]  # requires no check
    fake = FakeGitHub(polls=list(polls), statuses=statuses, rules=rules)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.PASSED
    assert SHA[:12] in result.summary
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == len(polls) + 1  # until all were complete twice in a row
    (step,) = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    assert (step["stage_id"], step["executor"], step["outcome"]) == ("wait_for_ci", "github", "passed")


async def test_failure_downloads_the_job_log(reporter: StepReporter, client: httpx.AsyncClient, run_id: str) -> None:
    log = "﻿" + "\n".join(f"2026-11-26T10:00:{i % 60:02d}.1234567Z line {i}" for i in range(2000)) + "\nE assert 1 == 2"
    runs = [
        _run("lint", "completed", "success"),
        _run("test (windows)", "completed", "failure", job_id=42),
        _run("sonar", "completed", "action_required", job_id=5, app="sonarcloud", app_id=SONAR_APP),
    ]
    statuses = [{"context": "ci/deploy", "state": "error", "description": "deploy broke", "target_url": None}]
    required = [{"context": "test (windows)"}, {"context": "sonar", "integration_id": SONAR_APP}]
    rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": required}}]
    protection = {"enabled": True, "required_status_checks": {"checks": [{"context": "ci/deploy", "app_id": None}]}}
    fake = FakeGitHub(polls=[runs], statuses=statuses, rules=rules, protection=protection, logs={42: log})
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert SHA[:12] in result.summary
    test, sonar, deploy = result.outputs["failures"]
    assert test["log_excerpt"].endswith("line 1999\nE assert 1 == 2")
    assert "2026-11-26T" not in test["log_excerpt"]  # Actions timestamps are stripped
    assert len(test["log_excerpt"].encode()) <= EXCERPT_BYTES
    assert test["url"] == f"https://github.com/{REPO}/actions/runs/9/job/42"
    stored = await client.get(f"/api/v1/artifacts/{test['log_ref']}")
    assert stored.status_code == httpx.codes.OK
    assert stored.text.startswith("line 0\n")  # the whole log, in the artifact store
    assert (sonar["log_excerpt"], "log_ref" in sonar) == ("sonar failed\n\nsee the log", False)  # not an Actions job
    assert (deploy["name"], deploy["conclusion"], deploy["log_excerpt"]) == ("ci/deploy", "error", "deploy broke")


async def test_required_checks_alone_decide(reporter: StepReporter, run_id: str) -> None:
    runs = [
        _run("test", "completed", "success"),
        _run("lint", "in_progress", job_id=3),  # an Actions job the rules do not require: holds nothing
        _run("docs", "completed", "failure", job_id=4),  # nor starts a fix
        _run("lint-bot", "completed", "failure", job_id=2, app="lint-bot", app_id=99),
    ]
    rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "test"}]}}]
    fake = FakeGitHub(polls=[runs], rules=rules)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.PASSED
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == 1  # the first poll where every required check passed


async def test_a_required_status_from_another_app_counts(reporter: StepReporter, run_id: str) -> None:
    runs = [
        _run("test", "completed", "failure"),  # not required: not red
        _run("lint-bot", "completed", "failure", job_id=2, app="lint-bot", app_id=99),  # not required: not red
    ]
    statuses = [
        {"context": "ci/other", "state": "failure", "target_url": None},  # not required: not red
        {"context": "ci/deploy", "state": "error", "description": "deploy broke", "target_url": None},  # required
    ]
    rules = [
        {"type": "pull_request", "parameters": {}},
        {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci/deploy"}]}},
    ]
    fake = FakeGitHub(polls=[runs], statuses=statuses, rules=rules)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert result.outputs["checks"] == 1  # the required status alone
    assert [f["name"] for f in result.outputs["failures"]] == ["ci/deploy"]


async def test_a_transient_error_reading_the_rules_only_skips_a_poll(reporter: StepReporter, run_id: str) -> None:
    statuses = [{"context": "ci/deploy", "state": "failure", "description": "deploy broke", "target_url": None}]
    rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci/deploy"}]}}]
    fake = FakeGitHub(
        polls=[[_run("test", "completed", "success")]], statuses=statuses, rules=rules, rules_failures=TRANSIENT
    )
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.FAILED_CHECKS  # not green from Actions alone while the rules were unreadable
    assert [f["name"] for f in result.outputs["failures"]] == ["ci/deploy"]
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == TRANSIENT + 1  # the skipped polls, then the required check


async def test_rules_the_app_may_not_read_leave_github_actions_to_decide(reporter: StepReporter, run_id: str) -> None:
    statuses = [{"context": "ci/deploy", "state": "failure", "description": "deploy broke", "target_url": None}]
    fake = FakeGitHub(polls=[[_run("test", "completed", "success")]], statuses=statuses, rules_status=403)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.PASSED


async def test_a_rate_limit_reading_the_rules_is_not_rules_the_app_may_not_read() -> None:
    limited = httpx.MockTransport(lambda _: httpx.Response(403, headers={"Retry-After": "60"}))
    async with github_client("t", api_url="https://gh.test", transport=limited) as client:
        with pytest.raises(GitHubError):
            await read_rules(client, "acme/widget")


async def test_another_apps_passing_check_does_not_make_ci_green(reporter: StepReporter, run_id: str) -> None:
    runs = [
        _run("test", "completed", "success", job_id=3),
        _run("lint-bot", "completed", "success", job_id=2, app="lint-bot", app_id=99),
    ]
    # a rule naming the check but requiring it from another App does not trust this one
    protection = {"enabled": True, "required_status_checks": {"checks": [{"context": "lint-bot", "app_id": 7}]}}
    fake = FakeGitHub(polls=[runs], protection=protection)
    result = await _wait(_activities(fake, reporter), run_id, timeout_s=0)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert result.outputs == {"timed_out": True, "pending": ["lint-bot"]}  # the required one, from App 7, never came


async def test_a_required_check_not_reported_yet_is_waited_for(reporter: StepReporter, run_id: str) -> None:
    sonar = _run("sonar", "completed", "failure", job_id=5, app="sonarcloud", app_id=SONAR_APP)
    passed = _run("test", "completed", "success")
    rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "sonar"}]}}]
    fake = FakeGitHub(polls=[[passed], [passed], [passed], [passed, sonar]], rules=rules)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.FAILED_CHECKS  # not green before the required check reported
    assert [f["name"] for f in result.outputs["failures"]] == ["sonar"]


@pytest.mark.parametrize("runs", [[_run("test", "completed", "success")], []], ids=["other checks", "no check"])
async def test_a_required_check_that_never_reports_times_out(
    reporter: StepReporter, run_id: str, runs: list[dict]
) -> None:
    protection = {"enabled": True, "required_status_checks": {"contexts": ["ci/deploy"]}}
    fake = FakeGitHub(polls=[runs], protection=protection, workflows=[])
    result = await _wait(_activities(fake, reporter), run_id, timeout_s=60, no_checks_grace_s=0)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert result.outputs == {"timed_out": True, "pending": ["ci/deploy"]}


async def test_another_apps_checks_alone_are_no_ci(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[_run("lint-bot", "completed", "success", app="lint-bot", app_id=99)]])
    result = await _wait(_activities(fake, reporter), run_id, no_checks_grace_s=0)

    assert result.outcome == StepOutcome.PASSED
    assert result.outputs == {"checks": 0}


async def test_expired_job_log_falls_back_to_the_check_output(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[_run("test", "completed", "failure", job_id=3)]])
    result = await _wait(_activities(fake, reporter), run_id)

    (failure,) = result.outputs["failures"]
    assert failure["log_excerpt"] == "test failed\n\nsee the log"
    assert "log_ref" not in failure


async def test_ci_that_never_finishes_times_out(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[_run("test", "in_progress")]])
    result = await _wait(_activities(fake, reporter), run_id, timeout_s=0)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert result.outputs == {"timed_out": True, "pending": ["test"]}


@pytest.mark.parametrize(
    ("conclusion", "outcome"), [("success", StepOutcome.PASSED), ("failure", StepOutcome.FAILED_CHECKS)]
)
async def test_a_concluded_check_github_left_in_progress_is_done(
    reporter: StepReporter, run_id: str, conclusion: str, outcome: StepOutcome
) -> None:
    fake = FakeGitHub(polls=[[_run("paths", "in_progress", conclusion), _run("ci-ok", "completed", "success", 2)]])
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == outcome
    assert "timed_out" not in result.outputs


@pytest.mark.parametrize(("workflows", "polls"), [(["ci.yml"], 3), ([], 1)], ids=["workflows", "no workflow"])
async def test_no_checks_at_all_pass_after_the_grace_or_at_once_without_workflows(
    reporter: StepReporter, run_id: str, workflows: list[str], polls: int
) -> None:
    fake = FakeGitHub(polls=[[]], workflows=workflows)
    result = await _wait(_activities(fake, reporter), run_id, no_checks_grace_s=60)

    assert result.outcome == StepOutcome.PASSED
    assert result.outputs == {"checks": 0}
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == polls  # a commit without workflows has no CI coming
    assert f"gh.test{PULL}" in fake.seen  # it made sure the PR does not conflict


async def test_app_not_installed_is_not_retried(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[]], fail_with=404)
    with pytest.raises(ApplicationError) as caught:
        await _wait(_activities(fake, reporter), run_id)
    assert caught.value.non_retryable
    assert TOKEN not in str(caught.value)


async def test_a_transient_error_only_skips_a_poll(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[_run("test", "completed", "success")]], transient=TRANSIENT)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.PASSED
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == TRANSIENT + 2  # the failed polls, then complete twice


async def test_timeout_still_reports_failures_already_known(reporter: StepReporter, run_id: str) -> None:
    runs = [_run("test", "completed", "failure", job_id=3), _run("deploy", "in_progress", job_id=4)]
    fake = FakeGitHub(polls=[runs])
    result = await _wait(_activities(fake, reporter), run_id, timeout_s=0)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert "timed_out" not in result.outputs  # a fix session can still act on the known failure
    assert result.outputs["pending"] == ["deploy"]
    assert [f["name"] for f in result.outputs["failures"]] == ["test"]


async def test_unchanged_checks_are_polled_with_their_etag(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(
        polls=[[_run("test", "in_progress")], [_run("test", "in_progress")], [_run("test", "completed", "success")]]
    )
    not_modified: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        response = await fake.handle(request)
        if request.url.path != CHECK_RUNS:
            return response
        etag = f'"{hash(response.content)}"'
        if request.headers.get("If-None-Match") == etag:
            not_modified.append(etag)
            return httpx.Response(304, headers={"ETag": etag})
        return httpx.Response(response.status_code, content=response.content, headers={"ETag": etag})

    github = run_scoped(FakeApi(TOKEN), httpx.MockTransport(handle))
    result = await _wait(CIActivities(github, reporter), run_id)  # one instance: its ETags span the polls

    assert result.outcome == StepOutcome.PASSED
    assert len(not_modified) == UNCHANGED_POLLS
