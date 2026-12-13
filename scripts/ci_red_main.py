"""
File a task for each CI job that failed on `main`: what `.github/workflows/ci-red-main.yaml` runs once CI ends red.

    uv run --no-project python scripts/ci_red_main.py <CI run id>

A red `main` nobody looks at stays red, and every PR merged after it lands on top of it. So each job that failed in the
run (a sharded job's shards counted as one, `ci-ok` left out: it only says another failed) gets one open issue,
`fact:ready` and `priority:high`, for fact to fix like any task. A job that already has one open (by its title) gets a
comment linking the new run instead, so a job red for days is one task. Closing the issue (its fix merged) lets the next
failure open a new one. The body links the run and the job and names no test: the log is read by whoever fixes it.

Needs `GITHUB_TOKEN` (`actions: read`, `issues: write`) and `GITHUB_REPOSITORY`.
"""

import json
import os
import re
import sys
import urllib.request

LABELS = ["fact:ready", "priority:high", "type:bug", "ci:red-main"]
MARKER_LABEL = "ci:red-main"
FAILED = {"failure", "timed_out"}
# Jobs that fail only because another did
NOT_A_CAUSE = {"ci-ok"}
SHARD = re.compile(r"\s*\(\d+/\d+\)$")


def github(method: str, path: str, body: dict | None = None) -> dict | list:
    """Return GitHub's JSON answer to `<method> /repos/<this repository>/<path>`."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.loads(response.read())


def failed_jobs(jobs: list[dict]) -> dict[str, dict]:
    """Return each failed job by its name without a shard suffix, the first failed shard's job standing for it."""
    failed: dict[str, dict] = {}
    for job in jobs:
        if job.get("conclusion") not in FAILED:
            continue
        name = SHARD.sub("", job["name"])
        if name not in NOT_A_CAUSE:
            failed.setdefault(name, job)
    return failed


def title(job: str) -> str:
    return f"CI: `{job}` fails on main"


def body(job: str, run: dict, job_url: str) -> str:
    return (
        f"The `{job}` job of CI failed on `main` at {run['head_sha']}: {job_url} (run {run['html_url']}).\n\n"
        "Find why from its log (`gh run view <run id> --log-failed`) and fix the cause, so the job passes on `main` "
        "again. If it fails only on one OS, fix it for that OS. Never delete, skip, mark xfail or loosen a test to "
        "make it pass, and never rerun until green: a test that fails without a code change is made deterministic "
        "(`.agents/skills/testing/SKILL.md`, Deterministic).\n\n"
        "Filed by `.github/workflows/ci-red-main.yaml`; a new failure of this job while this issue is open is added "
        "here as a comment."
    )


def comment(run: dict, job_url: str) -> str:
    return f"Failed again at {run['head_sha']}: {job_url} (run {run['html_url']})."


def report(run: dict, jobs: list[dict], open_issues: list[dict]) -> list[tuple[str, str, dict]]:
    """Return what to write for the run: `("create", "issues", body)` or `("comment", "issues/<n>/comments", body)`."""
    by_title = {issue["title"]: issue for issue in open_issues if "pull_request" not in issue}
    writes: list[tuple[str, str, dict]] = []
    for name, job in failed_jobs(jobs).items():
        issue = by_title.get(title(name))
        if issue is not None:
            writes.append(("comment", f"issues/{issue['number']}/comments", {"body": comment(run, job["html_url"])}))
        else:
            issue_body = {"title": title(name), "body": body(name, run, job["html_url"]), "labels": LABELS}
            writes.append(("create", "issues", issue_body))
    return writes


def main(args: list[str]) -> int:
    run_id = args[0]
    run = github("GET", f"actions/runs/{run_id}")
    jobs = github("GET", f"actions/runs/{run_id}/jobs?filter=latest&per_page=100")["jobs"]
    open_issues = github("GET", f"issues?state=open&labels={MARKER_LABEL}&per_page=100")
    for action, path, payload in report(run, jobs, open_issues):
        answer = github("POST", path, payload)
        print(f"ci_red_main: {action} {answer['html_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
