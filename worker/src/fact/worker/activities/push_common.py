"""
What the push activities share (`fact.worker.activities.plan_push`, `fact.worker.activities.push`).

A clone's task branch as a checkpoint reads it (`Branch`), a planning run's clone (`Clone`), the revocation of a push's
token (`revoke_push_token`), the end of a checkpoint refused for a secret the runner holds (`secret_refused`), and
whether an activity runs its last attempt (`last_attempt`).
"""

from dataclasses import dataclass

import httpx
from fact.core.activity_contract import CheckpointResult
from fact.core.enums import StepOutcome
from fact.core.github import GitHubError
from fact.core.logging import get_logger
from fact.core.types import RepoCheckout
from fact.worker.git_push import PushSecretError
from fact.worker.reporting import StepContext
from fact.worker.run_github import RunGitHub
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity

log = get_logger(__name__)


async def revoke_push_token(github: RunGitHub, token: str, step: StepContext) -> None:
    """Revoke the push's token; a revocation GitHub does not confirm is a warning on the step, never a failure."""
    try:
        await github.revoke(token)
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("push_token_not_revoked", run_id=step.run_id, error=str(exc) or type(exc).__name__)
        step.warn(f"warning: GitHub did not revoke the push's token, valid until it expires: {exc}")


@dataclass(frozen=True)
class Branch:
    """A clone's task branch, as a checkpoint reads it before pushing."""

    repo: RepoCheckout
    name: str
    git: WorkspaceGit
    head: str
    remote: str | None  # `origin/<branch>`: where the remote branch was at the last fetch or push; None if never
    on_default: bool  # the head is already on `origin/<default branch>`: no commit of the run to push


@dataclass(frozen=True)
class Clone:
    """A clone of a planning run: its checkpoints and its commit push its work branch."""

    repo: RepoCheckout
    git: WorkspaceGit


def secret_refused(repo: str, exc: PushSecretError, pushed: dict[str, str], step: StepContext) -> CheckpointResult:
    """End a checkpoint whose push `repo`'s commits refused for a secret the runner holds: `needs_human`, as a foreign push."""
    secret = f"{repo}: {exc}"
    step.finish(StepOutcome.NEEDS_HUMAN, secret, outputs={"pushed": pushed, "secret": secret})
    return CheckpointResult(pushed=pushed, recorded=True, secret=secret)


def last_attempt() -> bool:
    """Whether this is the activity's last attempt under its retry policy (True outside an activity)."""
    if not activity.in_activity():
        return True
    info = activity.info()
    limit = info.retry_policy.maximum_attempts if info.retry_policy is not None else 0
    return limit > 0 and info.attempt >= limit
