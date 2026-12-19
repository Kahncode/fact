"""The `wait_for_ci` tests' world: a scripted GitHub API, the CI activities on it, and a wait polled as the workflow polls."""

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fact.core.change_set_inputs import WaitForCIInput
from fact.core.types import PRRef, StepResult
from fact.worker.activities.ci import CIActivities
from fact.worker.reporting import StepReporter
from fact.worker.run_scope import acting
from run_scoped_github import RUN, FakeApi, run_scoped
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
WORKFLOWS = f"/repos/{REPO}/contents/.github/workflows"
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
    workflows: list[str] = field(default_factory=lambda: ["ci.yaml"])  # the commit's workflow files; none: no CI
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
        if (repository := self._repository(path)) is not None:
            return repository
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

    def _repository(self, path: str) -> httpx.Response | None:
        """Answer the repository, its default branch's rules and protection, or its workflows; None for another path."""
        if path == REPOSITORY:
            return httpx.Response(200, json={"full_name": REPO, "default_branch": "trunk"})
        if path == RULES:
            return self._rules()
        if path == BRANCH:
            return httpx.Response(200, json={"name": "trunk", "protection": self.protection})
        if path == WORKFLOWS:
            files = [{"type": "file", "name": name} for name in self.workflows]
            return httpx.Response(200, json=files) if files else httpx.Response(404, json={"message": "Not Found"})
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
