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

`workspace_changed`: whether the run has a change at all, a commit ahead of the PR's base or an uncommitted or
untracked file in any clone; without one, the steps that check, review or ship a change do nothing (`fact.sdk.changes`).

`checkpoint` with `allowed_paths` is the checkpoint of a step limited to those paths (`Agent(paths=...)`): before
anything else, a path the step touched outside them restores every clone to its start and pushes nothing
(`fact.worker.path_limit`); with every path allowed it goes on as above. With `read_only` (a `converse` session) no
path is allowed: any commit since the step's start or any uncommitted or untracked file is refused the same way.
`worktree_states` reads where such a step starts beside `branch_heads`: the tree of each clone's files as they are, so
its checkpoint counts and undoes only what it changed, never what another step left uncommitted before it.

`checkpoint` with `planning` is a planning run's checkpoint (`docs/spec/08-planning.md`, The planner): it lands the
clones' work on each repository's default branch instead of a task branch. With nothing uncommitted, no rebase stopped
and no commit off `origin/<default branch>` it records no step. Otherwise, as a `checkpoint` step: it commits what each
clone holds, fetches the default branch and lists the paths the commits off it touch; one outside the planning paths
(`planning_paths`) fails the step before any push (`refused`). Then each repository rebases onto the default branch and
pushes to it, fetching and rebasing again when the remote refuses it as not a fast-forward (`git_push.land_on_default`).
A rebase conflict pushes nothing of that repository and stays in progress in its clone for the agent (`conflict`, also
reported while the agent has not finished it), so the step's next turn is told to resolve it. Its `dirty` is read after
the push, so a stopped rebase keeps the workspace.

The commands run through `Runner.exec` (`git_push.push_branch`), so with the `docker` pool the push happens inside the
run's container. It is the only command of a run given a write installation token (`contents` and `workflows`), limited to the run's
repositories, asked of the API for the run (`fact.worker.run_github`), in its environment alone. `open_change_set` then opens or updates the PR from what GitHub holds.
"""

from dataclasses import dataclass

from fact.core.activity_contract import (
    BRANCH_HEADS,
    CHECKPOINT,
    PUSH_BRANCH,
    WORKSPACE_CHANGED,
    WORKTREE_STATES,
    BranchHeadsInput,
    CheckpointInput,
    CheckpointResult,
    PushBranchInput,
    WorkspaceChangedInput,
)
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.project_config import planning_path_allowed
from fact.core.types import RepoCheckout
from fact.worker.git_push import (
    PushError,
    PushRefusedError,
    PushRejectedError,
    ahead_of_default,
    commit_pending,
    fetch_default,
    land_on_default,
    push_branch,
    rebase_conflict,
    touched_paths,
)
from fact.worker.path_limit import refuse_outside, worktree_states
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit, branch_heads
from temporalio import activity
from temporalio.exceptions import ApplicationError

PUSH_STAGE = "push"
CHECKPOINT_STAGE = "checkpoint"


class PushActivities:
    """Without `github` the push gets no token: only a remote needing none (a local bare repository) takes it."""

    def __init__(self, runner: Runner, github: RunGitHub | None, reporter: StepReporter) -> None:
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
        async with self._reporter.step(
            spec.run_id, PUSH_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs
        ) as step:
            git = WorkspaceGit(self._runner, spec.handle, worktree)
            try:
                sha = await push_branch(
                    git,
                    spec.branch,
                    default_branch=spec.default_branch,
                    token=await self._write_token(spec.run_id, list(spec.handle.repos)),
                    log=step.log,
                )
            except PushRefusedError as exc:  # a bug or a tampered clone, not worth a retry
                raise ApplicationError(str(exc), non_retryable=True) from exc
            step.finish(StepOutcome.PASSED, f"pushed {spec.branch} at {sha[:12]}", outputs={"head_sha": sha})
        return sha

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:
        """Push every task branch with commits the run has not pushed (module docstring); record a step if any."""
        if spec.planning:
            return await self._planning(spec)
        if spec.limited and (refused := await refuse_outside(spec, self._runner, self._reporter)) is not None:
            return refused
        retry = activity.info().attempt > 1 if activity.in_activity() else False
        branches = [b for repo in spec.repos if (b := await self._branch(spec, repo)) is not None]
        dirty = [repo.full_name for repo in spec.repos if await self._dirty(spec, repo)]
        pushed = set(spec.pushed_heads)
        unpushed = [b for b in branches if b.head not in pushed and not b.on_default]
        if not any(retry or b.head != b.remote for b in unpushed):
            return CheckpointResult(dirty=dirty)
        async with self._reporter.step(spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt) as step:
            result = await self._push_all(spec, unpushed, step)
        return result.model_copy(update={"dirty": dirty})

    @activity.defn(name=BRANCH_HEADS)
    async def branch_heads(self, spec: BranchHeadsInput) -> dict[str, str]:
        """Return the commit each clone has checked out (full name -> SHA): a step's start, for its checkpoint."""
        return await branch_heads(self._runner, spec.handle)

    @activity.defn(name=WORKTREE_STATES)
    async def worktree_states(self, spec: BranchHeadsInput) -> dict[str, str]:
        """Return the tree of each clone's files, uncommitted and untracked included: a read-only step's start."""
        return await worktree_states(self._runner, spec.handle)

    @activity.defn(name=WORKSPACE_CHANGED)
    async def workspace_changed(self, spec: WorkspaceChangedInput) -> bool:
        """
        Whether the run has a change in any clone: a commit off its base, or an uncommitted or untracked file.

        The base is `origin/<default branch>`, the PR's (a resumed branch's own commits count). A clone git cannot
        read counts as changed, so a step is never skipped on a doubt.
        """
        for repo in spec.repos:
            worktree = spec.handle.repos.get(repo.full_name)
            if worktree is None:
                continue
            git = WorkspaceGit(self._runner, spec.handle, worktree)
            code, lines = await git("status", "--porcelain")
            if code != 0 or any(line.strip() for line in lines) or await ahead_of_default(git, repo.default_branch):
                return True
        return False

    async def _planning(self, spec: CheckpointInput) -> CheckpointResult:
        """Land each clone's work on its default branch (module docstring); record a step if there is any."""
        clones = [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]
        pending = [c for c in clones if await self._planning_pending(c)]
        if not pending:
            return CheckpointResult(dirty=[repo.full_name for repo in spec.repos if await self._dirty(spec, repo)])
        inputs = {"mode": "planning", "planning_paths": spec.planning_paths}
        async with self._reporter.step(
            spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs
        ) as step:
            try:
                result = await self._land_all(spec, pending, step)
            except PushError as exc:
                if not _last_attempt():
                    raise
                warning = f"warning: the planning checkpoint failed, the run goes on: {exc}"
                step.log(warning)
                step.finish(StepOutcome.FAILED_ERROR, warning, outputs={"warning": warning})
                result = CheckpointResult(recorded=True, warning=warning)
        dirty = [repo.full_name for repo in spec.repos if await self._dirty(spec, repo)]
        return result.model_copy(update={"dirty": dirty})

    async def _planning_pending(self, clone: _Clone) -> bool:
        """Whether a clone holds planning work to land: uncommitted changes, a stopped rebase, commits off `main`."""
        code, lines = await clone.git("status", "--porcelain")
        if code != 0 or any(line.strip() for line in lines):
            return True
        return await rebase_conflict(clone.git) is not None or await ahead_of_default(
            clone.git, clone.repo.default_branch
        )

    async def _land_all(self, spec: CheckpointInput, clones: list[_Clone], step: StepContext) -> CheckpointResult:
        """Commit, fetch and check every clone before any push, then land each; conflicts and refusals push nothing."""
        token = await self._write_token(spec.run_id, list(spec.handle.repos))
        conflicts: dict[str, list[str]] = {}
        outside: dict[str, list[str]] = {}
        landing: list[_Clone] = []
        for clone in clones:
            name, default = clone.repo.full_name, clone.repo.default_branch
            step.log(f"## {name}: onto {default}")
            stopped = await rebase_conflict(clone.git)
            if stopped is not None:
                step.log(f"a rebase onto {default} is still in progress: nothing pushed")
                conflicts[name] = stopped
                continue
            await commit_pending(clone.git, step.log)
            await fetch_default(clone.git, default, token, step.log)
            paths = await touched_paths(clone.git, default)
            if bad := [p for p in paths if not planning_path_allowed(p, spec.planning_paths)]:
                outside[name] = bad
            elif await ahead_of_default(clone.git, default):
                landing.append(clone)
        if outside:
            listed = "; ".join(f"{name}: {', '.join(paths)}" for name, paths in outside.items())
            allowed = ", ".join(spec.planning_paths) or "none"
            refused = f"commits touch paths outside the planning paths ({allowed}), nothing was pushed: {listed}"
            step.log(refused)
            step.finish(StepOutcome.FAILED_ERROR, refused, outputs={"refused": outside})
            return CheckpointResult(recorded=True, refused=refused)
        return await self._push_landing(landing, conflicts, token, step)

    async def _push_landing(
        self, landing: list[_Clone], conflicts: dict[str, list[str]], token: str | None, step: StepContext
    ) -> CheckpointResult:
        """Land each checked clone; a failure on the last attempt still reports the heads pushed before it."""
        pushed: dict[str, str] = {}
        landed_out: list[dict[str, object]] = []  # each push's commits and diff, for the planning view's Spec tab
        for clone in landing:
            name, default = clone.repo.full_name, clone.repo.default_branch
            step.log(f"## {name}: pushing to {default}")
            try:
                landed = await land_on_default(clone.git, default, token=token, log=step.log)
            except PushError as exc:
                if not _last_attempt():
                    raise
                warning = f"warning: the planning checkpoint of {name} failed, the run goes on: {exc}"
                step.log(warning)
                step.finish(StepOutcome.FAILED_ERROR, warning, outputs={"pushed": pushed, "warning": warning})
                return CheckpointResult(pushed=pushed, recorded=True, warning=warning)
            if landed.head is not None:
                pushed[name] = landed.head
                landed_out.append(landed.output(name))
            else:
                conflicts[name] = landed.conflict
        heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in pushed.items())
        if conflicts:
            listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in conflicts.items())
            conflict = f"a rebase onto the default branch stopped on a conflict, resolve it and continue: {listed}"
            summary = f"{conflict}; pushed {heads}" if heads else f"{conflict}; nothing pushed"
            step.log(conflict)
            outputs = {"pushed": pushed, "landed": landed_out, "conflict": conflicts}
            step.finish(StepOutcome.FAILED_ERROR, summary, outputs=outputs)
            return CheckpointResult(pushed=pushed, recorded=True, conflict=conflict)
        outputs = {"pushed": pushed, "landed": landed_out}
        step.finish(StepOutcome.PASSED, f"pushed {heads or 'nothing new'}", outputs=outputs)
        return CheckpointResult(pushed=pushed, recorded=True)

    def _clone(self, spec: CheckpointInput, repo: RepoCheckout) -> _Clone | None:
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return None
        return _Clone(repo=repo, git=WorkspaceGit(self._runner, spec.handle, worktree))

    async def _dirty(self, spec: CheckpointInput, repo: RepoCheckout) -> bool:
        """Whether the clone holds uncommitted changes; an unreadable status counts as dirty, losing nothing."""
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return False
        code, lines = await WorkspaceGit(self._runner, spec.handle, worktree)("status", "--porcelain")
        return code != 0 or any(line.strip() for line in lines)

    async def _push_all(self, spec: CheckpointInput, branches: list[_Branch], step: StepContext) -> CheckpointResult:
        token = await self._write_token(spec.run_id, list(spec.handle.repos))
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

    async def _write_token(self, run_id: str, full_names: list[str]) -> str | None:
        if self._github is None:
            return None
        return await self._github.token(run_id, full_names, "write")


@dataclass(frozen=True)
class _Branch:
    """A clone's task branch, as a checkpoint reads it before pushing."""

    repo: RepoCheckout
    name: str
    git: WorkspaceGit
    head: str
    remote: str | None  # `origin/<branch>`: where the remote branch was at the last fetch or push; None if never
    on_default: bool  # the head is already on `origin/<default branch>`: no commit of the run to push


@dataclass(frozen=True)
class _Clone:
    """A clone a planning checkpoint lands on its repository's default branch."""

    repo: RepoCheckout
    git: WorkspaceGit


def _last_attempt() -> bool:
    """Whether this is the activity's last attempt under its retry policy (True outside an activity)."""
    if not activity.in_activity():
        return True
    info = activity.info()
    limit = info.retry_policy.maximum_attempts if info.retry_policy is not None else 0
    return limit > 0 and info.attempt >= limit
