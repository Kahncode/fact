"""
Read CI for a commit through the GitHub REST API: check runs, commit statuses, and GitHub Actions job logs.

Only checks fact trusts decide whether CI is green (`docs/spec/14-dogfooding-and-safety.md`, Security strategy): the
check runs of GitHub Actions, and the checks and statuses the default branch's rules require (its rulesets and its
classic branch protection, read with the App's metadata and contents permissions). Any other app's check or status is
ignored, neither green nor red; with no rule requiring a check, GitHub Actions alone decides. A required check that has
not reported on the commit yet is pending (`missing`): GitHub blocks the merge until it does.

An Actions job held by a deployment protection rule (status `waiting`, its run listing `pending_deployments`) waits for
a person to approve an environment, not for CI: `approval_waits` names each such job's environments and its run's link.
A job whose deployment was rejected ends failed before any step ran; `rejection` says which environment and who.
"""

import re
from dataclasses import dataclass
from typing import Any

import httpx

PAGE_SIZE = 100
MAX_PAGES = 10  # 1,000 check runs on one commit is far more than any real CI
ACTIONS_APP = "github-actions"  # a check run of this app has the id of its Actions job
PASSING = frozenset({"success", "neutral", "skipped"})
COMPLETED = "completed"
EXPECTED = "expected"  # the status of a required check not reported yet, as GitHub shows it
WAITING = "waiting"  # a check run held by a deployment protection rule, among others
_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", re.MULTILINE)  # each Actions log line starts with one


@dataclass(frozen=True)
class CICheck:
    """One check run or commit status, normalized: `status` is `completed` once it has a `conclusion`."""

    name: str
    status: str
    conclusion: str | None
    url: str
    job_id: int | None = None  # GitHub Actions job, whose logs can be downloaded
    output: str = ""  # the check run's own output text, or a status's description
    app: str | None = None  # the slug of the GitHub App that made a check run; None for a commit status
    app_id: int | None = None  # that App's id, which a rule may require a check to come from

    @property
    def done(self) -> bool:
        return self.status == COMPLETED

    @property
    def failed(self) -> bool:
        return self.done and self.conclusion not in PASSING


def _check_run(run: dict[str, Any]) -> CICheck:
    app = (run.get("app") or {}).get("slug")
    out = run.get("output") or {}
    text = "\n\n".join(str(out[k]) for k in ("title", "summary", "text") if out.get(k))
    return CICheck(
        name=str(run.get("name", "")),
        status=str(run.get("status", "")),
        conclusion=run.get("conclusion"),
        url=str(run.get("html_url") or run.get("details_url") or ""),
        job_id=run.get("id") if app == ACTIONS_APP else None,
        output=text,
        app=app,
        app_id=(run.get("app") or {}).get("id"),
    )


def _status(status: dict[str, Any]) -> CICheck:
    state = str(status.get("state", ""))
    pending = state == "pending"
    return CICheck(
        name=str(status.get("context", "")),
        status="pending" if pending else COMPLETED,
        conclusion=None if pending else state,
        url=str(status.get("target_url") or ""),
        output=str(status.get("description") or ""),
    )


async def _check_runs(client: httpx.AsyncClient, full_name: str, sha: str) -> list[CICheck]:
    """Return the latest check run of each name on `sha` (GitHub's default `filter=latest`), every page."""
    runs: list[CICheck] = []
    for page in range(1, MAX_PAGES + 1):
        params = {"per_page": str(PAGE_SIZE), "page": str(page)}
        body = (await client.get(f"/repos/{full_name}/commits/{sha}/check-runs", params=params)).json()
        batch = body.get("check_runs") or []
        runs.extend(_check_run(r) for r in batch)
        if len(batch) < PAGE_SIZE or len(runs) >= int(body.get("total_count", 0)):
            break
    return runs


async def _statuses(client: httpx.AsyncClient, full_name: str, sha: str) -> list[CICheck]:
    """Return the latest commit status of each context on `sha` (the combined status)."""
    params = {"per_page": str(PAGE_SIZE)}
    body = (await client.get(f"/repos/{full_name}/commits/{sha}/status", params=params)).json()
    return [_status(s) for s in body.get("statuses") or []]


async def list_checks(client: httpx.AsyncClient, full_name: str, sha: str) -> list[CICheck]:
    """Every check run and commit status on `sha`."""
    return [*await _check_runs(client, full_name, sha), *await _statuses(client, full_name, sha)]


@dataclass(frozen=True)
class RequiredCheck:
    """A check or status the default branch's rules require: its name, and the App it must come from (None: any)."""

    context: str
    app_id: int | None = None

    def matches(self, check: CICheck) -> bool:
        """
        Whether `check` is this required one. A commit status carries no App, so it matches only a rule naming none.
        """
        return check.name == self.context and (self.app_id is None or check.app_id == self.app_id)


def _ruleset_checks(rules: object) -> list[RequiredCheck]:
    """Return the required checks of the active rules on a branch (`rules/branches/{branch}`)."""
    required = [
        rule.get("parameters") or {}
        for rule in (rules if isinstance(rules, list) else [])
        if isinstance(rule, dict) and rule.get("type") == "required_status_checks"
    ]
    return [
        RequiredCheck(str(c.get("context", "")), c.get("integration_id"))
        for params in required
        for c in params.get("required_status_checks") or []
    ]


def _protection_checks(branch: object) -> list[RequiredCheck]:
    """Return the required checks of the branch's classic protection (`branches/{branch}`); an `app_id` of -1 is any App."""
    protection = (branch.get("protection") if isinstance(branch, dict) else None) or {}
    required = protection.get("required_status_checks") or {}
    if not protection.get("enabled") or required.get("enforcement_level") == "off":
        return []
    if checks := required.get("checks"):
        return [
            RequiredCheck(str(c.get("context", "")), c.get("app_id") if c.get("app_id", -1) != -1 else None)
            for c in checks
        ]
    return [RequiredCheck(str(c)) for c in required.get("contexts") or []]


async def required_checks(client: httpx.AsyncClient, full_name: str) -> list[RequiredCheck]:
    """Every check or status the default branch's rulesets and classic protection require."""
    repo = (await client.get(f"/repos/{full_name}")).json()
    branch = str(repo.get("default_branch") or "main")
    params = {"per_page": str(PAGE_SIZE)}
    rules = (await client.get(f"/repos/{full_name}/rules/branches/{branch}", params=params)).json()
    protection = (await client.get(f"/repos/{full_name}/branches/{branch}")).json()
    return [*_ruleset_checks(rules), *_protection_checks(protection)]


def trusted(check: CICheck, required: list[RequiredCheck]) -> bool:
    """Whether `check` counts toward CI: a GitHub Actions check run, or a check or status the rules require."""
    return check.app == ACTIONS_APP or any(r.matches(check) for r in required)


def missing(checks: list[CICheck], required: list[RequiredCheck]) -> list[CICheck]:
    """Return a pending check for each required one no check on the commit matches yet, once per context."""
    names: dict[str, CICheck] = {}
    for r in required:
        if r.context and r.context not in names and not any(r.matches(c) for c in checks):
            names[r.context] = CICheck(name=r.context, status=EXPECTED, conclusion=None, url="")
    return list(names.values())


@dataclass(frozen=True)
class ApprovalWait:
    """A check waiting for a person to approve a deployment to `environment`, on the Actions run at `url`."""

    check: str
    environment: str
    url: str

    def output(self) -> dict[str, str]:
        return {"check": self.check, "environment": self.environment, "url": self.url}


def _run_url(job: dict[str, Any], full_name: str) -> str:
    """Return the Actions run's page: the job's page without its `/job/<id>` part."""
    html = str(job.get("html_url") or "")
    return (
        html.split("/job/", maxsplit=1)[0]
        if "/job/" in html
        else f"https://github.com/{full_name}/actions/runs/{job.get('run_id')}"
    )


async def approval_waits(client: httpx.AsyncClient, full_name: str, checks: list[CICheck]) -> list[ApprovalWait]:
    """
    Return the Actions jobs among `checks` that wait for a deployment approval: `waiting`, with a pending deployment.

    A `waiting` job whose run has no pending deployment waits for something else, and stays a running check.
    """
    waits: list[ApprovalWait] = []
    pending: dict[int, list[str]] = {}  # environments waiting, by Actions run
    for check in checks:
        if check.status != WAITING or check.job_id is None:
            continue
        job = (await client.get(f"/repos/{full_name}/actions/jobs/{check.job_id}")).json()
        run_id = int(job.get("run_id") or 0)
        if run_id and run_id not in pending:
            body = (await client.get(f"/repos/{full_name}/actions/runs/{run_id}/pending_deployments")).json()
            items = body if isinstance(body, list) else []
            names = [str((d.get("environment") or {}).get("name") or "") for d in items if isinstance(d, dict)]
            pending[run_id] = [n for n in names if n]
        url = _run_url(job, full_name)
        waits.extend(ApprovalWait(check.name, environment, url) for environment in pending.get(run_id, []))
    return waits


async def rejection(client: httpx.AsyncClient, full_name: str, job_id: int) -> str | None:
    """
    Say who rejected the deployment a failed Actions job waited for, or None if it was not rejected.

    A rejected job never ran a step; its run's approvals (`actions/runs/{id}/approvals`) name who rejected which
    environment.
    """
    job = (await client.get(f"/repos/{full_name}/actions/jobs/{job_id}")).json()
    run_id = job.get("run_id")
    if job.get("steps") or not run_id:
        return None
    reviews = (await client.get(f"/repos/{full_name}/actions/runs/{run_id}/approvals")).json()
    for review in reviews if isinstance(reviews, list) else []:
        if not isinstance(review, dict) or review.get("state") != "rejected":
            continue
        names = ", ".join(f"`{(e or {}).get('name')}`" for e in review.get("environments") or []) or "an environment"
        by = (review.get("user") or {}).get("login") or "someone"
        comment = str(review.get("comment") or "").strip()
        return f"the deployment to {names} was rejected by @{by}" + (f": {comment}" if comment else "")
    return None


async def job_log(client: httpx.AsyncClient, full_name: str, job_id: int) -> str:
    """Download an Actions job's log (GitHub redirects to a signed URL), without the per-line timestamps."""
    response = await client.get(f"/repos/{full_name}/actions/jobs/{job_id}/logs")
    return _TIMESTAMP.sub("", response.text.lstrip("﻿"))
