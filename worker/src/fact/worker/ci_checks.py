"""
Read CI for a commit through the GitHub REST API beyond its checks: deployment approvals and GitHub Actions job logs.

Which checks decide whether CI is green is the default branch's rules' to say (`fact.worker.merge_rules`).

An Actions job held by a deployment protection rule (status `waiting`, its run listing `pending_deployments`) waits for
a person to approve an environment, not for CI: `approval_waits` names each such job's environments and its run's link.
A job whose deployment was rejected ends failed before any step ran; `rejection` says which environment and who.
"""

import re
from dataclasses import dataclass
from typing import Any

import httpx
from fact.core.github.checks import CICheck

WAITING = "waiting"  # a check run held by a deployment protection rule, among others
_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", re.MULTILINE)  # each Actions log line starts with one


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
