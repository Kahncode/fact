"""
What the push activities share (`fact.worker.activities.plan_push`, `fact.worker.activities.push`).

A clone's task branch as a checkpoint reads it (`Branch`), a planning run's clone (`Clone`), the revocation of a push's
token (`revoke_push_token`), the push of one branch of a checkpoint and what ends the checkpoint there
(`push_checkpoint_branch`), and whether an activity runs its last attempt (`last_attempt`).
"""

from dataclasses import dataclass

import httpx
from fact.core.enums import StepOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.github import GitHubError
from fact.core.logging import get_logger
from fact.core.types import RepoCheckout
from fact.worker.git_push import push_branch
from fact.worker.push_errors import PushRejectedError, PushSecretError, PushTooLargeError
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


async def push_checkpoint_branch(  # noqa: PLR0913 - the push's options are keyword-only
    branch: Branch,
    pushed: dict[str, str],
    step: StepContext,
    *,
    url: str,
    token: str | None,
    held: dict[str, str],
) -> CheckpointResult | None:
    """
    Push one branch of a checkpoint and record its new head in `pushed`; None when the checkpoint goes on.

    A branch taken over (`foreign`) or commits holding a secret the runner holds (`secret`) end the checkpoint: the step
    finishes `needs_human` and the checkpoint's result is returned, never retried. So does a file over GitHub's size
    limit (`too_large`), its step `failed_error`. Any other `PushError` is the caller's.
    """
    repo = branch.repo.full_name
    step.log(f"## {repo}: {branch.name} at {branch.head[:12]}")
    try:
        pushed[repo] = await push_branch(
            branch.git,
            branch.name,
            url=url,
            default_branch=branch.repo.default_branch,
            token=token,
            log=step.log,
            held=held,
            found=step.pushed_secrets.extend,
        )
    except PushRejectedError as exc:
        foreign = f"{repo}: {exc}; the branch was taken over"
        step.log(foreign)
        step.finish(StepOutcome.NEEDS_HUMAN, foreign, outputs={"pushed": pushed, "foreign": foreign})
        return CheckpointResult(pushed=pushed, recorded=True, foreign=foreign)
    except PushSecretError as exc:  # the commits keep it
        secret = f"{repo}: {exc}"
        step.finish(StepOutcome.NEEDS_HUMAN, secret, outputs={"pushed": pushed, "secret": secret})
        return CheckpointResult(pushed=pushed, recorded=True, secret=secret)
    except PushTooLargeError as exc:  # no later push of the branch can pass
        too_large = f"{repo}: {exc}"
        step.log(too_large)
        step.finish(StepOutcome.FAILED_ERROR, too_large, outputs={"pushed": pushed, "warning": too_large})
        return CheckpointResult(pushed=pushed, recorded=True, too_large=too_large)
    return None


def last_attempt() -> bool:
    """Whether this is the activity's last attempt under its retry policy (True outside an activity)."""
    if not activity.in_activity():
        return True
    info = activity.info()
    limit = info.retry_policy.maximum_attempts if info.retry_policy is not None else 0
    return limit > 0 and info.attempt >= limit
