"""wait_for_ci against a mocked GitHub API, reporting to the real API app: pending then green, failures with logs."""

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fact.core.change_set_inputs import WaitForCIInput
from fact.core.enums import StepOutcome
from fact.core.types import PRRef, StepResult
from fact.worker.activities.ci import EXCERPT_BYTES, CIActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_scope import acting
from run_scoped_github import RUN, FakeApi, run_scoped
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

REPO = "acme/widget"
SHA = "0123456789abcdef0123456789abcdef01234567"  # a fake commit SHA
FOREIGN = "f" * 40  # a commit someone else pushed to the PR
PR = PRRef(repo=REPO, number=7, url=f"https://github.com/{REPO}/pull/7", head_sha=SHA)
TOKEN = "ghs_ci_secret_42"  # noqa: S105 - fake
CHECK_RUNS = f"/repos/{REPO}/commits/{SHA}/check-runs"
STATUS = f"/repos/{REPO}/commits/{SHA}/status"
PULL = f"/repos/{REPO}/pulls/7"
REPOSITORY = f"/repos/{REPO}"
RULES = f"/repos/{REPO}/rules/branches/trunk"
BRANCH = f"/repos/{REPO}/branches/trunk"
SONAR_APP = 57789
JOB_LOGS = f"/repos/{REPO}/actions/jobs/{{}}/logs"
BLOB = "https://blob.test/logs/{}"
TRANSIENT = 2  # polls that answer 502 before GitHub recovers
UNCHANGED_POLLS = 2  # a pending poll repeated, and the green one read twice in a row


def _run(  # noqa: PLR0913, PLR0917
    name: str,
    status: str,
    conclusion: str | None = None,
    job_id: int = 1,
    app: str = "github-actions",
    app_id: int = 15368,
) -> dict:
    url = f"https://github.com/{REPO}/actions/runs/9/job/{job_id}"
    out = {"title": f"{name} failed", "summary": "see the log", "text": None}
    return {
        "id": job_id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "html_url": url,
        "app": {"slug": app, "id": app_id},
        "output": out,
    }


@dataclass
class FakeGitHub:
    """Answers each poll with the next scripted list of check runs (the last one repeats), plus fixed statuses."""

    polls: list[list[dict]]
    statuses: list[dict] = field(default_factory=list)
    rules: list[dict] = field(default_factory=list)  # the default branch's active rules (its rulesets)
    protection: dict = field(default_factory=dict)  # its classic branch protection
    logs: dict[int, str] = field(default_factory=dict)  # job id -> log; a missing job answers 410 (expired)
    fail_with: int | None = None
    transient: int = 0  # first check-run polls that answer 502
    mergeable_state: str = "clean"  # what the PR says once no check ran: `dirty` when it conflicts with its base
    pull_failures: int = 0  # first PR reads that answer 502
    rules_failures: int = 0  # first reads of the default branch's rules that answer 502
    rules_status: int = 200  # what reading the rules answers after those: 403 when the App may not read them
    pull_head: str = SHA  # the head the PR answers about: another SHA is a stale answer from before the push
    pull_reads: int = 0
    jobs: dict[int, dict] = field(default_factory=dict)  # job id -> the Actions job
    pending: dict[int, list[dict]] = field(default_factory=dict)  # Actions run id -> its pending deployments
    approvals: dict[int, list[dict]] = field(default_factory=dict)  # Actions run id -> its deployment reviews
    seen: list[str] = field(default_factory=list)

    async def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: C901, PLR0911
        path = request.url.path
        self.seen.append(f"{request.url.host}{path}")
        if self.fail_with:
            return httpx.Response(self.fail_with, json={"message": "nope"})
        if path == CHECK_RUNS and self.transient > 0:
            self.transient -= 1
            return httpx.Response(502, json={"message": "Bad Gateway"})
        if path == CHECK_RUNS:
            runs = self.polls.pop(0) if len(self.polls) > 1 else self.polls[0]
            return httpx.Response(200, json={"total_count": len(runs), "check_runs": runs})
        if path in {PULL, STATUS}:
            return self._fixed(path)
        if path == f"/repos/{REPO}/commits/{FOREIGN}":
            return httpx.Response(200, json={"sha": FOREIGN, "author": {"login": "maintainer"}})
        if path == REPOSITORY:
            return httpx.Response(200, json={"full_name": REPO, "default_branch": "trunk"})
        if path == RULES:
            return self._rules()
        if path == BRANCH:
            return httpx.Response(200, json={"name": "trunk", "protection": self.protection})
        if (actions := self._actions(path)) is not None:
            return actions
        for job_id, text in self.logs.items():
            if path == JOB_LOGS.format(job_id):
                return httpx.Response(302, headers={"Location": BLOB.format(job_id)})
            if request.url.host == "blob.test" and path == f"/logs/{job_id}":
                assert "authorization" not in request.headers  # the signed URL needs no token, and must not get it
                return httpx.Response(200, text=text)
        return httpx.Response(410, json={"message": "Gone"})

    def _actions(self, path: str) -> httpx.Response | None:
        """Answer an Actions job, or its run's pending deployments or deployment reviews; None for another path."""
        for job_id, job in self.jobs.items():
            if path == f"/repos/{REPO}/actions/jobs/{job_id}":
                return httpx.Response(200, json=job)
        for run_id, items in self.pending.items():
            if path == f"/repos/{REPO}/actions/runs/{run_id}/pending_deployments":
                return httpx.Response(200, json=items)
        for run_id, items in self.approvals.items():
            if path == f"/repos/{REPO}/actions/runs/{run_id}/approvals":
                return httpx.Response(200, json=items)
        return None

    def _rules(self) -> httpx.Response:
        """Answer the default branch's rules: 502 for the first `rules_failures` reads, then `rules_status`."""
        if self.rules_failures > 0:
            self.rules_failures -= 1
            return httpx.Response(502, json={"message": "Bad Gateway"})
        if self.rules_status != httpx.codes.OK:
            return httpx.Response(self.rules_status, json={"message": "Resource not accessible by integration"})
        return httpx.Response(200, json=self.rules)

    def _fixed(self, path: str) -> httpx.Response:
        """Answer the PR (read when no check ran) or the commit statuses, which never change during a test."""
        if path == PULL and self.pull_failures > 0:
            self.pull_failures -= 1
            return httpx.Response(502, json={"message": "Bad Gateway"})
        if path == PULL:
            self.pull_reads += 1
            body = {
                "mergeable": self.mergeable_state != "dirty",
                "mergeable_state": self.mergeable_state,
                "head": {"sha": self.pull_head, "ref": "fact/gh-7"},
            }
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"state": "pending", "statuses": self.statuses})


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


def _activities(fake: FakeGitHub, reporter: StepReporter) -> CIActivities:
    return CIActivities(run_scoped(FakeApi(TOKEN), httpx.MockTransport(fake.handle)), reporter)


async def _wait(activities: CIActivities, run_id: str, *, poll_s: float = 30.0, **kw: object) -> StepResult:
    """Poll as the workflow does, one activity per poll `poll_s` apart (without sleeping), until one ends the wait."""
    done, wait = False, {"run_id": run_id, "stage_id": "wait_for_ci", "attempt": 1, "started_at": datetime.now(UTC)}
    for poll in itertools.count(1):  # pytest-timeout ends a wait that never ends
        spec = WaitForCIInput.model_validate(
            {**wait, **kw, "pr": PR, "poll": poll, "waited_s": (poll - 1) * poll_s, "done_before": done}
        )
        with acting(RUN):
            polled = await ActivityEnvironment().run(activities.wait_for_ci, spec)
        if polled.result is not None:
            return polled.result
        done = polled.done
    raise AssertionError  # unreachable


async def test_pending_then_success(reporter: StepReporter, client: httpx.AsyncClient, run_id: str) -> None:
    polls = [
        [_run("lint", "queued")],
        [_run("lint", "completed", "success"), _run("test", "in_progress", job_id=2)],
        [_run("lint", "completed", "success"), _run("test", "completed", "skipped", job_id=2)],
    ]
    statuses = [{"context": "ci/other", "state": "success", "target_url": "https://ci.test/1"}]
    fake = FakeGitHub(polls=list(polls), statuses=statuses)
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
    required = [{"context": "sonar", "integration_id": SONAR_APP}]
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


async def test_a_required_status_from_another_app_counts(reporter: StepReporter, run_id: str) -> None:
    runs = [
        _run("test", "completed", "success"),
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
    assert result.outputs["checks"] == 2  # noqa: PLR2004 - Actions' test and the required status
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
    assert fake.seen.count(f"gh.test{CHECK_RUNS}") == TRANSIENT + 2  # the skipped polls, then complete twice


async def test_rules_the_app_may_not_read_leave_github_actions_to_decide(reporter: StepReporter, run_id: str) -> None:
    statuses = [{"context": "ci/deploy", "state": "failure", "description": "deploy broke", "target_url": None}]
    fake = FakeGitHub(polls=[[_run("test", "completed", "success")]], statuses=statuses, rules_status=403)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.PASSED


async def test_another_apps_passing_check_does_not_make_ci_green(reporter: StepReporter, run_id: str) -> None:
    runs = [
        _run("test", "completed", "failure", job_id=3),
        _run("lint-bot", "completed", "success", job_id=2, app="lint-bot", app_id=99),
    ]
    # a rule naming the check but requiring it from another App does not trust this one
    protection = {"enabled": True, "required_status_checks": {"checks": [{"context": "lint-bot", "app_id": 7}]}}
    fake = FakeGitHub(polls=[runs], protection=protection)
    result = await _wait(_activities(fake, reporter), run_id)

    assert result.outcome == StepOutcome.FAILED_CHECKS
    assert result.outputs["checks"] == 1
    assert [f["name"] for f in result.outputs["failures"]] == ["test"]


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


async def test_no_checks_at_all_pass_after_the_grace(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[]])
    result = await _wait(_activities(fake, reporter), run_id, no_checks_grace_s=0)

    assert result.outcome == StepOutcome.PASSED
    assert result.outputs == {"checks": 0}
    assert f"gh.test{PULL}" in fake.seen  # it made sure the PR does not conflict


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


async def test_a_stale_answer_about_the_previous_head_is_not_a_conflict(reporter: StepReporter, run_id: str) -> None:
    fake = FakeGitHub(polls=[[]], mergeable_state="dirty", pull_head="0" * 40)  # GitHub has not seen the push yet
    result = await _wait(_activities(fake, reporter), run_id, no_checks_grace_s=0)

    assert result.outcome == StepOutcome.PASSED  # no conflict known for this head, and no CI: nothing to wait for
    assert fake.pull_reads == 1  # one read per poll: the poll is the retry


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
