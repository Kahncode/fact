"""
A planning commit's PR (`open_plan_pr`, `merge_plan_pr`) against a mocked GitHub API.

Its files are judged by GitHub's list alone, a rename by both its paths; a file outside the planning paths refuses it
before any merge; the merge is one squash commit at the checked head as soon as GitHub's rules allow it (waiting for a
required check, never for one no rule requires), and a refusal says why.
"""

import json
from dataclasses import dataclass, field

import httpx
import pytest
from fact.core.github import GitHubApp
from fact.core.plan_inputs import MergePlanPRInput, OpenPlanPRInput
from fact.core.types import PRRef
from fact.worker.activities.plan_pr import PlanPRActivities
from fact.worker.reporting import StepReporter
from planning_git import reporter
from temporalio.testing import ActivityEnvironment

__all__ = ["reporter"]  # fixtures

REPO = "acme/widget"
BRANCH = "fact/plan-1"
HEAD = "head1"
TOKEN = "ghs_plan_secret_42"  # noqa: S105 - fake
PATHS = ["docs/**", "*.md"]
PULL = f"/repos/{REPO}/pulls/7"
PR = PRRef(repo=REPO, number=7, url=f"https://github.com/{REPO}/pull/7", head_sha=HEAD)
REFUSED = 405


@dataclass
class FakeGitHub:
    """The repository, the work branch's PR and its files as GitHub lists them; records every write."""

    files: list[dict] = field(default_factory=lambda: [{"filename": "docs/spec/plan.md", "status": "modified"}])
    heads: list[str] = field(default_factory=lambda: [HEAD])  # the PR's head per read, the last one kept
    merge_status: int = 200
    merged: bool = False
    state: str = "clean"  # the PR's `mergeable_state`
    required: list[str] = field(default_factory=list)  # the checks the default branch's ruleset requires
    check_runs: list[dict] = field(default_factory=list)
    writes: list[tuple[str, str, dict | None]] = field(default_factory=list)

    async def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per route
        path, method = request.url.path, request.method
        if method != "GET" and not path.endswith("/access_tokens"):
            self.writes.append((method, path, json.loads(request.content) if request.content else None))
        if (static := STATIC.get((method, path))) is not None:
            return httpx.Response(static[0], json=static[1])
        if path == f"{PULL}/files":
            return httpx.Response(200, json=self.files if request.url.params.get("page", "1") == "1" else [])
        if path == f"{PULL}/merge":
            if self.merge_status != httpx.codes.OK:
                return httpx.Response(self.merge_status, json={"message": "Repository rule violations found"})
            return httpx.Response(200, json={"merged": True, "sha": "squashed1"})
        if path.endswith("/check-runs"):
            return httpx.Response(200, json={"total_count": len(self.check_runs), "check_runs": self.check_runs})
        if path == f"/repos/{REPO}/rules/branches/main":
            checks = [{"context": name} for name in self.required]
            rules = [{"type": "required_status_checks", "parameters": {"required_status_checks": checks}}]
            return httpx.Response(200, json=rules if checks else [])
        if path.startswith(f"/repos/{REPO}/git/refs/heads/"):
            return httpx.Response(204)
        head = self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]
        pull = {"merged": self.merged, "merge_commit_sha": "squashed0", "head": {"sha": head}}
        return httpx.Response(200, json=pull | {"mergeable": True, "mergeable_state": self.state})


STATIC: dict[tuple[str, str], tuple[int, object]] = {
    ("GET", f"/repos/{REPO}/installation"): (200, {"id": 7, "account": {"login": "acme"}}),
    ("POST", "/app/installations/7/access_tokens"): (201, {"token": TOKEN, "expires_at": "2099-01-01T00:00:00Z"}),
    ("GET", f"/repos/{REPO}"): (200, {"default_branch": "main", "html_url": f"https://github.com/{REPO}"}),
    ("GET", f"/repos/{REPO}/pulls"): (200, []),  # no open PR yet
    ("POST", f"/repos/{REPO}/pulls"): (201, {"number": 7, "html_url": PR.url}),
    ("GET", f"/repos/{REPO}/commits/{HEAD}/status"): (200, {"statuses": []}),
    ("GET", f"/repos/{REPO}/branches/main"): (200, {"name": "main", "protection": {"enabled": False}}),
}


@pytest.fixture(scope="module")
def private_key() -> str:
    from change_set_github import private_key as make  # noqa: PLC0415 - a slow key, once per module

    return make()


def _activities(fake: FakeGitHub, key: str, reporter: StepReporter) -> PlanPRActivities:
    github = GitHubApp(1, key, api_url="https://gh.test", transport=httpx.MockTransport(fake.handle))
    return PlanPRActivities(github, reporter, head_delay_s=0)


async def _open(fake: FakeGitHub, key: str, reporter: StepReporter, run_id: str) -> object:
    spec = OpenPlanPRInput(
        run_id=run_id, repo=REPO, branch=BRANCH, head_sha=HEAD, title="docs: plan x", body="b", planning_paths=PATHS
    )
    return await ActivityEnvironment().run(_activities(fake, key, reporter).open_plan_pr, spec)


async def test_a_pr_whose_files_are_all_under_the_planning_paths_passes_once_github_shows_the_pushed_head(
    private_key: str, reporter: StepReporter, run_id: str
) -> None:
    fake = FakeGitHub(heads=["older", HEAD])  # GitHub moves the reused PR's head to the push a moment later

    result = await _open(fake, private_key, reporter, run_id)

    assert (result.pr, result.outside, result.problem) == (PR, [], None)  # type: ignore[attr-defined]
    assert [(m, p) for m, p, _ in fake.writes] == [("POST", f"/repos/{REPO}/pulls")]


async def test_a_file_outside_the_planning_paths_on_githubs_list_refuses_the_pr_naming_it(
    private_key: str, reporter: StepReporter, run_id: str
) -> None:
    files = [
        {"filename": "docs/spec/plan.md", "status": "modified"},
        {"filename": "docs/moved.md", "status": "renamed", "previous_filename": "worker/src/app.py"},
        {"filename": "core/x.py", "status": "added"},
    ]
    fake = FakeGitHub(files=files)

    result = await _open(fake, private_key, reporter, run_id)

    assert result.outside == ["core/x.py", "worker/src/app.py"]  # type: ignore[attr-defined]
    assert "core/x.py, worker/src/app.py" in result.problem  # type: ignore[attr-defined]
    assert "nothing was merged" in result.problem  # type: ignore[attr-defined]
    assert not [p for _, p, _ in fake.writes if p.endswith("/merge")]


async def test_a_pr_at_a_head_fact_did_not_push_is_refused(
    private_key: str, reporter: StepReporter, run_id: str
) -> None:
    result = await _open(FakeGitHub(heads=["someone-else"]), private_key, reporter, run_id)

    assert result.problem is not None  # type: ignore[attr-defined]
    assert "someone-else" in result.problem  # type: ignore[attr-defined]


def _run(name: str, conclusion: str | None) -> dict:
    status = "completed" if conclusion else "in_progress"
    return {"name": name, "status": status, "conclusion": conclusion, "app": {"slug": "github-actions", "id": 15368}}


async def _merge(fake: FakeGitHub, key: str, reporter: StepReporter, run_id: str, **fields: object) -> object:
    spec = MergePlanPRInput(run_id=run_id, pr=PR, branch=BRANCH, title="docs(spec): x", message="- y", **fields)
    return await ActivityEnvironment().run(_activities(fake, key, reporter).merge_plan_pr, spec)


async def test_where_nothing_is_required_it_merges_at_once_as_one_squash_commit_whatever_check_runs(
    private_key: str, reporter: StepReporter, run_id: str
) -> None:
    fake = FakeGitHub(state="unstable", check_runs=[_run("ci", None), _run("lint", "failure")])

    result = await _merge(fake, private_key, reporter, run_id)

    assert (result.merged, result.problem, result.waiting) == ("squashed1", None, None)  # type: ignore[attr-defined]
    merge, delete = fake.writes
    assert merge[2] is not None
    assert (merge[1], merge[2]["merge_method"], merge[2]["sha"]) == (f"{PULL}/merge", "squash", HEAD)
    assert (merge[2]["commit_title"], merge[2]["commit_message"]) == ("docs(spec): x", "- y")
    assert delete[:2] == ("DELETE", f"/repos/{REPO}/git/refs/heads/{BRANCH}")


@pytest.mark.parametrize(
    ("state", "conclusion", "merged", "waiting", "problem"),
    [
        ("blocked", None, None, "ci", None),  # the required check runs: wait, merge nothing
        ("blocked", "failure", None, None, "ci"),  # it failed: stop
        ("clean", "success", "squashed1", None, None),  # its first pass: merge
    ],
)
async def test_a_required_check_holds_the_merge_until_its_first_pass(  # noqa: PLR0913, PLR0917 - the table's row
    private_key: str,
    reporter: StepReporter,
    run_id: str,
    state: str,
    conclusion: str | None,
    merged: str | None,
    waiting: str | None,
    problem: str | None,
) -> None:
    fake = FakeGitHub(state=state, required=["ci"], check_runs=[_run("ci", conclusion), _run("other", None)])

    result = await _merge(fake, private_key, reporter, run_id)

    assert result.merged == merged  # type: ignore[attr-defined]
    assert (waiting in (result.waiting or "")) if waiting else result.waiting is None  # type: ignore[attr-defined]
    assert (problem in (result.problem or "")) if problem else result.problem is None  # type: ignore[attr-defined]
    assert bool([p for _, p, _ in fake.writes if p.endswith("/merge")]) == (merged is not None)


async def test_a_wait_past_its_time_and_a_pr_behind_its_base_merge_nothing(
    private_key: str, reporter: StepReporter, run_id: str
) -> None:
    held = FakeGitHub(state="blocked", required=["ci"], check_runs=[_run("ci", None)])
    late = await _merge(held, private_key, reporter, run_id, waited_s=60.0, timeout_s=60.0)
    behind = FakeGitHub(state="behind")
    landed = await _merge(behind, private_key, reporter, run_id)

    assert "could not merge within 1 min" in (late.problem or "")  # type: ignore[attr-defined]
    assert (landed.behind, landed.merged) == (True, None)  # type: ignore[attr-defined]
    assert not held.writes + behind.writes


async def test_a_merge_github_refuses_says_why_and_keeps_the_branch(
    private_key: str, reporter: StepReporter, run_id: str
) -> None:
    fake = FakeGitHub(merge_status=REFUSED)

    result = await _merge(fake, private_key, reporter, run_id)

    assert result.merged is None
    assert result.problem is not None
    assert "Repository rule violations found" in result.problem
    assert not [w for w in fake.writes if w[0] == "DELETE"]
