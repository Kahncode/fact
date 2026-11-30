"""
`push_branch`: push the run's branch from its clone, as a `shell` step in stage `push`, in the `workspace` zone.

`checkpoint`: at the end of a step that writes, push each clone's task branch holding commits the run has not pushed,
with the same mechanics, as a `shell` step in stage `checkpoint`; with nothing to push it records no step. A clone has
new commits when its head is not among the run's pushed heads, not the remote task branch's last known head
(`origin/<branch>`) and not already on `origin/<default branch>`: a session that committed nothing pushes nothing. A
retry pushes again every head the run has not recorded, so a repository an earlier attempt pushed is reported too. A
push the remote refuses as not a fast-forward is a foreign push: reported as `foreign`, never retried. Any other
failure is retried by the activity's policy; the last attempt reports it as a `warning` on the step instead of failing.
Every checkpoint also reports the clones with uncommitted changes (`dirty`, from `git status --porcelain`), so a long
wait keeps a workspace whose teardown would lose them.

The commands run through `Runner.exec` (`git_push.push_branch`), so with the `docker` pool the push happens inside the
run's container. It is the only command of a run given a write installation token (`contents` and `workflows`), limited to the run's
repositories, in its environment alone. `open_change_set` then opens or updates the PR from what GitHub holds.
"""

from dataclasses import dataclass

from fact.core.activity_contract import (
    CHECKPOINT,
    PUSH_BRANCH,
    CheckpointInput,
    CheckpointResult,
    PushBranchInput,
)
from fact.core.enums import StepKind, StepOutcome
from fact.core.github import GitHubApp
from fact.core.types import RepoCheckout
from fact.worker.git_push import PushError, PushRefusedError, PushRejectedError, push_branch
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity
from temporalio.exceptions import ApplicationError

PUSH_STAGE = "push"
CHECKPOINT_STAGE = "checkpoint"
# `workflows` too: GitHub refuses an App token's push touching `.github/workflows/` without it.
WRITE_PERMISSIONS = {"contents": "write", "workflows": "write"}


class PushActivities:
    """Without a `github` App the push gets no token: only a remote needing none (a local bare repository) takes it."""

    def __init__(self, runner: Runner, github: GitHubApp | None, reporter: StepReporter) -> None:
        self._runner = runner
        self._github = github
        self._reporter = reporter

    @activity.defn(name=PUSH_BRANCH)
    async def push_branch(self, spec: PushBranchInput) -> str:
        """Push `spec.branch`, LFS objects first and without pre-push hooks; return the commit pushed."""
        worktree = spec.handle.repos.get(spec.repo)
        if worktree is None:
            msg = f"repository {spec.repo!r} is not in the workspace"
            raise ApplicationError(msg, non_retryable=True)
        inputs = {"repo": spec.repo, "branch": spec.branch}
        async with self._reporter.step(spec.run_id, PUSH_STAGE, StepKind.SHELL, spec.attempt, inputs=inputs) as step:
            git = WorkspaceGit(self._runner, spec.handle, worktree)
            try:
                sha = await push_branch(
                    git,
                    spec.branch,
                    default_branch=spec.default_branch,
                    token=await self._write_token(list(spec.handle.repos)),
                    log=step.log,
                )
            except PushRefusedError as exc:  # a bug or a tampered clone, not worth a retry
                raise ApplicationError(str(exc), non_retryable=True) from exc
            step.finish(StepOutcome.PASSED, f"pushed {spec.branch} at {sha[:12]}", outputs={"head_sha": sha})
        return sha

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:
        """Push every task branch with commits the run has not pushed (module docstring); record a step if any."""
        retry = activity.info().attempt > 1 if activity.in_activity() else False
        branches = [b for repo in spec.repos if (b := await self._branch(spec, repo)) is not None]
        dirty = [repo.full_name for repo in spec.repos if await self._dirty(spec, repo)]
        pushed = set(spec.pushed_heads)
        unpushed = [b for b in branches if b.head not in pushed and not b.on_default]
        if not any(retry or b.head != b.remote for b in unpushed):
            return CheckpointResult(dirty=dirty)
        async with self._reporter.step(spec.run_id, CHECKPOINT_STAGE, StepKind.SHELL, spec.attempt) as step:
            result = await self._push_all(spec, unpushed, step)
        return result.model_copy(update={"dirty": dirty})

    async def _dirty(self, spec: CheckpointInput, repo: RepoCheckout) -> bool:
        """Whether the clone holds uncommitted changes; an unreadable status counts as dirty, losing nothing."""
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return False
        code, lines = await WorkspaceGit(self._runner, spec.handle, worktree)("status", "--porcelain")
        return code != 0 or any(line.strip() for line in lines)

    async def _push_all(self, spec: CheckpointInput, branches: list[_Branch], step: StepContext) -> CheckpointResult:
        token = await self._write_token(list(spec.handle.repos))
        pushed: dict[str, str] = {}
        for branch in branches:
            step.log(f"## {branch.repo.full_name}: {branch.name} at {branch.head[:12]}")
            try:
                pushed[branch.repo.full_name] = await push_branch(
                    branch.git, branch.name, default_branch=branch.repo.default_branch, token=token, log=step.log
                )
            except PushRejectedError as exc:
                foreign = f"{branch.repo.full_name}: {exc}; the branch was taken over"
                step.log(foreign)
                step.finish(StepOutcome.NEEDS_HUMAN, foreign, outputs={"pushed": pushed, "foreign": foreign})
                return CheckpointResult(pushed=pushed, recorded=True, foreign=foreign)
            except PushError as exc:
                if not isinstance(exc, PushRefusedError) and not _last_attempt():  # a refusal never passes on a retry
                    raise
                warning = f"warning: the checkpoint of {branch.repo.full_name} failed, the run goes on: {exc}"
                step.log(warning)
                step.finish(StepOutcome.FAILED_ERROR, warning, outputs={"pushed": pushed, "warning": warning})
                return CheckpointResult(pushed=pushed, recorded=True, warning=warning)
        heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in pushed.items())
        step.finish(StepOutcome.PASSED, f"pushed {heads}", outputs={"pushed": pushed})
        return CheckpointResult(pushed=pushed, recorded=True)

    async def _branch(self, spec: CheckpointInput, repo: RepoCheckout) -> _Branch | None:
        """Read a clone's task branch: its head, the remote branch's last known head, whether `main` has it."""
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return None
        git = WorkspaceGit(self._runner, spec.handle, worktree)
        name = spec.handle.branches.get(repo.full_name, repo.branch)
        code, lines = await git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}")
        if code != 0 or not lines:
            return None
        head = lines[0].strip()
        code, lines = await git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{name}^{{commit}}")
        remote = lines[0].strip() if code == 0 and lines else None
        on_default = await git.ok("merge-base", "--is-ancestor", head, f"refs/remotes/origin/{repo.default_branch}")
        return _Branch(repo=repo, name=name, git=git, head=head, remote=remote, on_default=on_default)

    async def _write_token(self, full_names: list[str]) -> str | None:
        if self._github is None:
            return None
        return (await self._github.repositories_token(full_names, WRITE_PERMISSIONS)).token


@dataclass(frozen=True)
class _Branch:
    """A clone's task branch, as a checkpoint reads it before pushing."""

    repo: RepoCheckout
    name: str
    git: WorkspaceGit
    head: str
    remote: str | None  # `origin/<branch>`: where the remote branch was at the last fetch or push; None if never
    on_default: bool  # the head is already on `origin/<default branch>`: no commit of the run to push


def _last_attempt() -> bool:
    """Whether this is the activity's last attempt under its retry policy (True outside an activity)."""
    if not activity.in_activity():
        return True
    info = activity.info()
    limit = info.retry_policy.maximum_attempts if info.retry_policy is not None else 0
    return limit > 0 and info.attempt >= limit
