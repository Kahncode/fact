"""
When a planning PR may merge: as soon as GitHub's own rules allow it (`docs/spec/planning-sessions.md`, Landing the spec).

A plan's PR changes only planning files (`open_plan_pr` checked GitHub's list of them), so it waits for what the
repository requires and nothing more: GitHub's `mergeable_state` says it, counting a required check that has not
started as missing. `merge_verdict` reads it once:

- `clean`, `unstable` (a check no rule requires fails or still runs) or `has_hooks`: merge now. Where nothing is
  required, nothing is waited on, running or not.
- `blocked`: wait (`waiting` says for what: the required checks still pending, else a review or another rule), unless a
  required check failed, which stops the merge (`problem`).
- `behind` or `dirty`: the default branch must be merged into the work branch first (`behind`).
- not known yet (GitHub computes it in the background after a push): wait.

The merge itself names the head (`sha`), so a push in between is refused by GitHub, and a refusal is read again: still
held, it waits; behind, it lands again; anything else is `problem`, saying why.
"""

from typing import Any

import httpx
from fact.core.github import GitHubError
from fact.core.github.checks import list_checks
from fact.core.plan_inputs import MergePlanPRInput, MergePlanPRResult
from fact.worker.activities.merge import REFUSED_STATUSES
from fact.worker.merge_rules import read_rules
from fact.worker.pull_requests import OUT_OF_DATE_STATES, merge_state

MERGEABLE_STATES = frozenset({"clean", "unstable", "has_hooks"})  # GitHub lets it merge now
HELD_STATE = "blocked"  # a required check, a review or another rule holds it
COMPUTING = "GitHub is still working out whether the PR can merge"


async def held_by(client: httpx.AsyncClient, repo: str, head_sha: str) -> MergePlanPRResult:
    """Say why a `blocked` PR waits: its required checks pending (or `problem`: one failed), else another rule."""
    rules = await read_rules(client, repo)
    if rules.requires_checks:
        counted = rules.counted(await list_checks(client, repo, head_sha))
        if failed := [c.name for c in counted if c.failed]:
            return MergePlanPRResult(problem=f"the required checks failed: {', '.join(failed)}")
        if pending := [c.name for c in counted if not c.done]:
            return MergePlanPRResult(waiting=f"waiting for the required checks: {', '.join(pending)}")
    return MergePlanPRResult(waiting="waiting for what the repository's rules require, such as a review")


async def merge_verdict(
    client: httpx.AsyncClient, spec: MergePlanPRInput, current: dict[str, Any], delay_s: float
) -> MergePlanPRResult:
    """Merge the PR now if GitHub's rules allow it; else say what it waits on, that it is behind, or why it cannot."""
    pr = spec.pr
    head = (current.get("head") or {}).get("sha")
    if head != pr.head_sha:
        return MergePlanPRResult(problem=f"{pr.url} is at {head}, not at {pr.head_sha} fact pushed: nothing was merged")
    state = current.get("mergeable_state") if current.get("mergeable") is not None else None
    if state in OUT_OF_DATE_STATES:
        return MergePlanPRResult(behind=True)
    if state == HELD_STATE:
        return await held_by(client, pr.repo, pr.head_sha)
    if state not in MERGEABLE_STATES:
        return MergePlanPRResult(waiting=COMPUTING if state in {None, "unknown"} else f"mergeable_state {state}")
    return await _merge(client, spec, delay_s)


async def _merge(client: httpx.AsyncClient, spec: MergePlanPRInput, delay_s: float) -> MergePlanPRResult:
    """Squash-merge at the checked head; a refusal is read again: held, it waits; behind, it lands again."""
    pr = spec.pr
    body = {"merge_method": "squash", "sha": pr.head_sha, "commit_title": spec.title, "commit_message": spec.message}
    try:
        answer = (await client.put(f"/repos/{pr.repo}/pulls/{pr.number}/merge", json=body)).json()
    except GitHubError as exc:
        if exc.status_code not in REFUSED_STATUSES:
            raise
        state = await merge_state(client, pr.repo, pr.number, pr.head_sha, delay_s=delay_s)
        if state in OUT_OF_DATE_STATES:
            return MergePlanPRResult(behind=True)
        if state in {HELD_STATE, None}:
            return MergePlanPRResult(waiting=f"GitHub holds the merge: {exc.github_message or exc}")
        return MergePlanPRResult(problem=f"GitHub refused to merge {pr.url} (mergeable_state {state}): {exc}")
    return MergePlanPRResult(merged=str(answer.get("sha") or ""))
