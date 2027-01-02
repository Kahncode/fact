"""
`merge_change_set`: merge a run's PRs through the GitHub App, each only at the head commit CI passed on.

Before merging a PR it checks that the PR's head is still the commit the run pushed and CI passed on, and that every
check the default branch's rules count there (`fact.worker.merge_rules`: the required ones, else GitHub Actions') is
complete and passing; if not, it merges nothing more and says `refused`. A check the rules do not count does not stop
it. The merge
itself names that commit too (`sha`), so a push in between is refused by GitHub.

PRs are merged in order, skipping any already merged (a retried attempt, or an earlier round after the base moved on);
the first one GitHub refuses stops the rest. The activity then reads that PR's `mergeable_state` to say why:
`out_of_date` when it conflicts with or is behind its base (`dirty`, `behind`), or when GitHub says the base branch was
modified during the merge (its `mergeable_state` lags behind and may still read `clean`), which the workflow fixes by
merging the base, else `refused` (branch protection, head moved on), so the workflow falls back to waiting for a person. A
transient GitHub error is retried by Temporal; bad credentials or a missing PR or App fail without a retry.

Each call is reported as a step (stage `merge`): its inputs the PRs and the merge method, its outputs the `result` and,
when a PR did not merge, the `reason`: the checks not green, the head that moved, or GitHub's answer. It answers the
same two (`MergeAnswer`), which the workflow tells a person.
It passed only when every PR merged. A retry reports the same attempt again.
"""

from typing import Any

import httpx
from fact.core.activity_contract import MERGE_CHANGE_SET
from fact.core.change_set_inputs import MergeAnswer, MergeChangeSetInput, MergeResult
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.github import GitHubAccess, GitHubError
from fact.core.github.checks import list_checks
from fact.core.logging import get_logger
from fact.core.types import PRRef
from fact.worker.github_errors import raise_for_github
from fact.worker.merge_rules import read_rules
from fact.worker.pull_requests import OUT_OF_DATE_STATES, REFUSED_STATUSES, merge_state
from fact.worker.reporting import StepContext, StepReporter
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

BASE_MODIFIED = "base branch was modified"  # GitHub's refusal when the base moved during the merge


async def not_green(client: httpx.AsyncClient, pr: PRRef, current: dict[str, Any]) -> str | None:
    """
    Why the PR must not merge at `pr.head_sha`: its head moved on since CI, or a check the rules count is not green.

    None when it may merge. The plan's commit (`fact.worker.activities.plan_pr`) asks it too.
    """
    head = (current.get("head") or {}).get("sha")
    if head != pr.head_sha:
        return f"head is {head}, not the commit CI passed on"
    checks = await list_checks(client, pr.repo, pr.head_sha)
    rules = await read_rules(client, pr.repo)
    if bad := rules.blocking(checks):
        return "CI not green: " + ", ".join(bad)
    return None


class MergeActivities:
    """Control zone: merges PRs with the GitHub App, reported as a step."""

    def __init__(self, github: GitHubAccess | None, reporter: StepReporter, merge_state_delay_s: float = 2.0) -> None:
        self._github = github
        self._reporter = reporter
        self._delay_s = merge_state_delay_s

    @activity.defn(name=MERGE_CHANGE_SET)
    async def merge_change_set(self, spec: MergeChangeSetInput) -> MergeAnswer:
        """Merge every PR of `spec.prs` with `spec.method`; at the first refusal, say why and stop."""
        inputs = {"prs": [pr.model_dump() for pr in spec.prs], "merge_method": spec.method}
        async with self._reporter.step(
            spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, inputs=inputs
        ) as step:
            github = self._github
            if github is None:
                msg = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"
                raise ApplicationError(msg, non_retryable=True)
            for pr in spec.prs:
                result, reason = await self._merge(github, pr, spec.method, step)
                if result != "merged":
                    step.log(reason)
                    step.finish(StepOutcome.FAILED_ERROR, reason, {"result": result, "reason": reason})
                    return MergeAnswer(result=result, reason=reason)
            urls = ", ".join(pr.url for pr in spec.prs)
            step.finish(StepOutcome.PASSED, f"merged {urls} ({spec.method})", {"result": "merged"})
        return MergeAnswer(result="merged")

    async def _merge(self, github: GitHubAccess, pr: PRRef, method: str, step: StepContext) -> tuple[MergeResult, str]:
        """Merge one PR; return the result and, when it did not merge, why."""
        body = {"merge_method": method, "sha": pr.head_sha}
        try:
            token = await github.installation_token(pr.repo)
            async with github.api_client(token.token) as client:
                current = (await client.get(f"/repos/{pr.repo}/pulls/{pr.number}")).json()
                if current.get("merged"):
                    log.info("pr_already_merged", pr=pr.url)  # a retried attempt, or an earlier round of the run
                    step.log(f"{pr.url}: merged already")
                    return "merged", ""
                if (unsafe := await not_green(client, pr, current)) is not None:
                    log.warning("merge_skipped", pr=pr.url, sha=pr.head_sha, reason=unsafe)
                    return "refused", f"{pr.url} was not merged: {unsafe}"
                try:
                    await client.put(f"/repos/{pr.repo}/pulls/{pr.number}/merge", json=body)
                except GitHubError as exc:
                    if exc.status_code not in REFUSED_STATUSES:
                        raise
                    return await self._refused(client, pr, exc)
        except GitHubError as exc:
            raise_for_github(exc)
            raise ApplicationError(str(exc)) from exc
        except httpx.HTTPError as exc:
            msg = f"merging {pr.url} failed: {type(exc).__name__}: {exc}"
            raise ApplicationError(msg) from exc
        log.info("pr_merged", pr=pr.url, method=method, sha=pr.head_sha)
        step.log(f"{pr.url}: merged at {pr.head_sha} ({method})")
        return "merged", ""

    async def _refused(self, client: httpx.AsyncClient, pr: PRRef, exc: GitHubError) -> tuple[MergeResult, str]:
        """Read why GitHub refused the merge: out of date with its base, or anything else."""
        state = await merge_state(client, pr.repo, pr.number, pr.head_sha, delay_s=self._delay_s)
        log.warning("merge_refused", pr=pr.url, error=str(exc), mergeable_state=state)
        answer = exc.github_message or f"HTTP {exc.status_code}"
        reason = f"GitHub refused to merge {pr.url}: {answer} (mergeable_state: {state or 'unknown'})"
        base_moved = BASE_MODIFIED in exc.github_message.lower()
        return "out_of_date" if base_moved or state in OUT_OF_DATE_STATES else "refused", reason
