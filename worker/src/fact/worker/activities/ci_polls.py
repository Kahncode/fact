"""
The reads of one poll of the wait for CI (`fact.worker.activities.ci`): the PR's head, its checks, and the PR itself.

A poll keeps only the checks fact trusts (GitHub Actions' and those the default branch's rules require,
`fact.worker.ci_checks`; rules the App may not read leave Actions alone). A required check that has not reported on the
commit yet is a pending one (`ci_checks.missing`), as GitHub blocks the merge on it: the wait goes on until it reports or
`timeout_s`, which names it among the pending checks. While no check has appeared, it also reads
the PR: one that conflicts with its base ends the wait at once, and no check at all after `no_checks_grace_s` passes.
A transient GitHub error only skips a poll; a permanent one (`PERMANENT_STATUSES`) is raised.
"""

from collections.abc import Awaitable, Callable

import httpx
from fact.core.change_set_inputs import WaitForCIInput
from fact.core.enums import StepOutcome
from fact.core.github import ETagCache, GitHubAccess, GitHubError
from fact.core.github.checks import CICheck, list_checks
from fact.core.types import BranchHead, PRRef
from fact.worker.ci_checks import ApprovalWait, approval_waits, missing, required_checks, trusted
from fact.worker.pr_heads import pr_head
from fact.worker.pull_requests import merge_state
from fact.worker.reporting import StepContext

PERMANENT_STATUSES = frozenset({401, 404, 422})  # bad credentials, commit or App not found, bad request
UNREADABLE_RULES = frozenset({403, 404})  # the App may not read the rules or protection: GitHub Actions alone decides
Ending = Callable[[StepContext], Awaitable[None]]


async def _trusted(client: httpx.AsyncClient, repo: str, checks: list[CICheck], notes: list[str]) -> list[CICheck]:
    """
    Keep the checks fact trusts: GitHub Actions' and those the default branch's rules require (`ci_checks.trusted`).

    A required check missing from the commit is added as pending (`ci_checks.missing`): another App may not have posted
    it yet, and GitHub blocks the merge until it does.

    Rules the App may not read (403, 404) leave GitHub Actions alone to decide, saying so in the step's log. Any other
    error is raised to `_poll`, so a transient one skips the poll instead of counting only Actions for it.
    """
    try:
        required = await required_checks(client, repo)
    except GitHubError as exc:
        if exc.status_code not in UNREADABLE_RULES:
            raise
        notes.append(f"reading the default branch's rules failed, counting only GitHub Actions: {exc}")
        required = []
    kept = [c for c in checks if trusted(c, required)]
    if ignored := sorted({c.name for c in checks} - {c.name for c in kept}):
        notes.append(f"ignored, neither from GitHub Actions nor required by the rules: {', '.join(ignored)}")
    if expected := missing(checks, required):
        notes.append(f"required, not reported on the commit yet: {', '.join(c.name for c in expected)}")
    return [*kept, *expected]


class CIPolls:
    """What one poll of the wait for CI reads from GitHub; `CIActivities` subclasses it."""

    @staticmethod
    async def _head(
        github: GitHubAccess, spec: WaitForCIInput, notes: list[str], etags: ETagCache
    ) -> BranchHead | None:
        """Read the PR's head (`fact.worker.pr_heads`); None without `own_heads` to check it against, or after a transient error."""
        pr = spec.pr
        if not spec.own_heads:
            return None
        try:
            token = await github.installation_token(pr.repo)
            async with github.api_client(token.token, etags) as client:
                body = (await client.get(f"/repos/{pr.repo}/pulls/{pr.number}")).json()
                return await pr_head(client, pr, body, spec.own_heads)
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise
            notes.append(f"reading the PR's head failed, polling again: {exc}")
        except httpx.HTTPError as exc:
            notes.append(f"reading the PR's head failed, polling again: {type(exc).__name__}: {exc}")
        return None

    @staticmethod
    async def _no_checks(github: GitHubAccess, spec: WaitForCIInput, notes: list[str]) -> Ending | None:
        """
        No check yet: end the wait if the PR conflicts with its base, or if no CI came within the grace; else None.

        GitHub starts no `pull_request` workflow on a PR that conflicts with its base (`mergeable_state` `dirty`), so it
        is read on every poll without checks: a conflict ends `failed_checks` with `outputs.conflict` at once, and the
        workflow merges the base instead of waiting for a CI that never comes. Past `no_checks_grace_s` without a conflict
        (any other state, or none known for this head yet), the repository has no CI: `passed`. A transient error
        reading the PR only skips the poll.
        """
        pr = spec.pr
        try:
            token = await github.installation_token(pr.repo)
            async with github.api_client(token.token) as client:
                state = await merge_state(client, pr.repo, pr.number, pr.head_sha, tries=1)  # the poll retries
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise
            notes.append(f"reading the PR failed, polling again: {exc}")
            return None
        except httpx.HTTPError as exc:
            notes.append(f"reading the PR failed, polling again: {type(exc).__name__}: {exc}")
            return None
        if state == "dirty":
            summary = f"{pr.url} conflicts with its base branch, so no CI runs on {pr.head_sha[:12]}"

            async def conflict(step: StepContext) -> None:
                step.log(summary)
                step.finish(StepOutcome.FAILED_CHECKS, summary, {"checks": 0, "conflict": True})

            return conflict
        if spec.waited_s < spec.no_checks_grace_s:
            return None

        async def no_ci(step: StepContext) -> None:
            step.log(f"no CI check or status on the commit (mergeable_state {state}): nothing to wait for")
            step.finish(StepOutcome.PASSED, f"no CI checks on {pr.head_sha[:12]}", {"checks": 0})

        return no_ci

    @staticmethod
    async def _poll(
        github: GitHubAccess, pr: PRRef, notes: list[str], etags: ETagCache
    ) -> tuple[list[CICheck], list[ApprovalWait]] | None:
        """
        List the checks and those waiting for a deployment approval; None after a transient error.

        One bad poll in an hour's wait does not end it.
        """
        try:
            token = await github.installation_token(pr.repo)  # cached until near expiry
            async with github.api_client(token.token, etags) as client:
                checks = await list_checks(client, pr.repo, pr.head_sha)
                kept = await _trusted(client, pr.repo, checks, notes) if checks else checks
                return kept, await approval_waits(client, pr.repo, kept)
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise
            notes.append(f"polling CI failed, trying again: {exc}")
        except httpx.HTTPError as exc:
            notes.append(f"polling CI failed, trying again: {type(exc).__name__}: {exc}")
        return None
