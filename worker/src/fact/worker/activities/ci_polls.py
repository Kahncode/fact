"""
The reads of one poll of the wait for CI (`fact.worker.activities.ci`): the PR's head, its checks, and the PR itself.

A poll reads the default branch's rules on every poll and keeps only the checks they count
(`fact.worker.merge_rules`): the required ones where checks are required, a required check not reported on the commit
yet being a pending one (GitHub blocks the merge on it), else GitHub Actions'. Rules the App may not read leave Actions
alone, and the log says so. While no counted check has reported, it also reads the PR: one that conflicts with its base
ends the wait at once. Where checks are required the wait then goes on for them; where none is, a commit without a
workflow file passes at once, and one with workflows passes once no check came within `no_checks_grace_s`.
A transient GitHub error only skips a poll; a permanent one (`PERMANENT_STATUSES`) is raised.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx
from fact.core.change_set_inputs import WaitForCIInput
from fact.core.enums import StepOutcome
from fact.core.github import ETagCache, GitHubAccess, GitHubError
from fact.core.github.checks import CICheck, list_checks
from fact.core.types import BranchHead, PRRef
from fact.worker.ci_checks import ApprovalWait, approval_waits
from fact.worker.merge_rules import EXPECTED, MergeRules, has_workflows, read_rules
from fact.worker.pr_heads import pr_head
from fact.worker.pull_requests import merge_state
from fact.worker.reporting import StepContext

PERMANENT_STATUSES = frozenset({401, 404, 422})  # bad credentials, commit or App not found, bad request
Ending = Callable[[StepContext], Awaitable[None]]


@dataclass(frozen=True)
class Polled:
    """What one poll read: the counted checks (a pending one per required check not reported), and the rules."""

    checks: list[CICheck]
    waits: list[ApprovalWait]  # among `checks`, those waiting for a person to approve a deployment
    rules: MergeRules

    @property
    def reported(self) -> bool:
        """Whether any counted check has appeared on the commit; a required one not reported yet has not."""
        return any(c.status != EXPECTED for c in self.checks)


def _note(rules: MergeRules, checks: list[CICheck], counted: list[CICheck], notes: list[str]) -> None:
    """Say in the step's log what the rules made of the commit's checks."""
    if not rules.readable:
        notes.append("the App may not read the default branch's rules: counting only GitHub Actions")
    if ignored := rules.ignored(checks):
        why = "not required by the default branch's rules" if rules.requires_checks else "not from GitHub Actions"
        notes.append(f"ignored, {why}: {', '.join(ignored)}")
    if expected := [c.name for c in counted if c.status == EXPECTED]:
        notes.append(f"required, not reported on the commit yet: {', '.join(expected)}")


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
    async def _no_checks(
        github: GitHubAccess, spec: WaitForCIInput, notes: list[str], rules: MergeRules
    ) -> Ending | None:
        """
        No counted check yet: end the wait if the PR conflicts with its base, or if no CI is coming; else None.

        GitHub starts no `pull_request` workflow on a PR that conflicts with its base (`mergeable_state` `dirty`), so it
        is read on every poll without checks: a conflict ends `failed_checks` with `outputs.conflict` at once, and the
        workflow merges the base instead of waiting for a CI that never comes. Where the rules require checks, the wait
        goes on for them. Where they require none, a commit without a workflow file has no CI and passes at once; one
        with workflows passes past `no_checks_grace_s` (none of them runs for this change). Rules the App could not
        read keep the grace, as they may require a check another App posts. A transient error only skips the poll.
        """
        pr = spec.pr
        try:
            token = await github.installation_token(pr.repo)
            async with github.api_client(token.token) as client:
                state = await merge_state(client, pr.repo, pr.number, pr.head_sha, tries=1)  # the poll retries
                waits_anyway = state == "dirty" or rules.requires_checks or not rules.readable
                workflows = waits_anyway or await has_workflows(client, pr.repo, pr.head_sha)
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
        if rules.requires_checks or (workflows and spec.waited_s < spec.no_checks_grace_s):
            return None
        why = "it has workflows, but none ran" if workflows else "the commit has no workflow and the rules require none"

        async def no_ci(step: StepContext) -> None:
            step.log(f"no CI check on the commit (mergeable_state {state}), {why}: nothing to wait for")
            step.finish(StepOutcome.PASSED, f"no CI checks on {pr.head_sha[:12]}", {"checks": 0})

        return no_ci

    @staticmethod
    async def _poll(github: GitHubAccess, pr: PRRef, notes: list[str], etags: ETagCache) -> Polled | None:
        """
        List the checks the rules count and those waiting for a deployment approval; None after a transient error.

        One bad poll in an hour's wait does not end it.
        """
        try:
            token = await github.installation_token(pr.repo)  # cached until near expiry
            async with github.api_client(token.token, etags) as client:
                checks = await list_checks(client, pr.repo, pr.head_sha)
                rules = await read_rules(client, pr.repo)
                counted = rules.counted(checks)
                _note(rules, checks, counted, notes)
                return Polled(counted, await approval_waits(client, pr.repo, counted), rules)
        except GitHubError as exc:
            if exc.status_code in PERMANENT_STATUSES:
                raise
            notes.append(f"polling CI failed, trying again: {exc}")
        except httpx.HTTPError as exc:
            notes.append(f"polling CI failed, trying again: {type(exc).__name__}: {exc}")
        return None
