"""
The planning half of the push activities (`PushActivities` extends this class with the task branch's push).

`checkpoint` with `planning` is a planning run's checkpoint (`docs/spec/planning-sessions.md`, The planner): nothing
reaches the default branch before the session's commit. A session limited to paths (`allowed_paths`, AI edit's
`.fact/**`) is checked first, as any limited step's (`fact.worker.path_limit.refuse_outside`): a change outside restores
the clones to their heads at the turn's start and pushes nothing. It commits what each clone holds, then pushes each
work branch (the session's own, `fact/plan/<...>` for planning, never the task's branch) as `PushActivities.checkpoint` pushes one, fast-forward only (a
rejection is a foreign head, as for any task branch), and records on its step what the work branch changes against the
default branch, each file with its diff (`outputs.changes`, `fact.worker.plan_changes`), the planning view's Spec tab. A
clone with the merge of a commit stopped on a conflict pushes nothing (`conflict`, until the agent commits the merge).
It returns each clone's head once done (`heads`), with which the session tells a turn that changed nothing. Its log
gives the time of each part: the commit, the token, the secret check, LFS, the push and reading the changes.

`land_plan`, the first part of a planning session's commit, is in `fact.worker.activities.land_plan`.

`PlanPushActivities` also holds what both halves share: reading a clone's task branch, its status and the write token.
Each step that pushes asks for a write token of its own and revokes it through GitHub as soon as its pushes end,
pushed or not (`_push_token`): a token caught in the sandbox is worth nothing afterwards. Every push is checked for
secrets first (`git_push.check_secrets`) against what the runner holds (`held`, its settings' secrets), the read
tokens this process gave the run's commands (never one minted for the check) and the push's own write token: one of
those refuses it like a foreign push (`secret_refused`; for `land_plan`, its `problem`), and a betterleaks finding
alone is pushed with a warning and a `secret_scrubbed` on the step (`StepContext.pushed_secrets`). A revocation
GitHub does not confirm is a warning on the step (`outputs.warning`), never a failed push: the token then lasts until
it expires.
"""

import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager

from fact.core.enums import StepExecutor, StepOutcome
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.held_secrets import process_held
from fact.core.logging import get_logger
from fact.core.plan_inputs import LandPlanInput
from fact.core.types import RepoCheckout
from fact.worker.activities.land_plan import LandPlanActivities
from fact.worker.activities.push_common import (
    Branch,
    Clone,
    last_attempt,
    revoke_push_token,
    secret_refused,
)
from fact.worker.git_push import PushError, PushRejectedError, PushSecretError, push_branch, took
from fact.worker.path_limit import refuse_outside
from fact.worker.plan_changes import work_changes
from fact.worker.plan_land import commit_pending, stopped_merge
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit, branch_heads
from temporalio import activity

CHECKPOINT_STAGE = "checkpoint"
log = get_logger(__name__)


class PlanPushActivities(LandPlanActivities):
    """Without `github` the push gets no token: only a remote needing none (a local bare repository) takes it."""

    def __init__(
        self,
        runner: Runner,
        github: RunGitHub | None,
        reporter: StepReporter,
        held: Callable[[], Mapping[str, str]] = process_held,
    ) -> None:
        self._runner = runner
        self._github = github
        self._reporter = reporter
        self._held = held  # the secrets the runner holds (its settings'), which no push may carry

    def _run_held(self, run_id: str) -> dict[str, str]:
        """
        Return what no push of the run may carry: the runner's secrets and its read tokens (the push adds its own).

        Only the read tokens this process gave the run's commands (`RunGitHub.held_tokens`): one minted now would be
        one the sandbox never saw, so none is asked for.
        """
        held = dict(self._held())
        tokens = self._github.held_tokens(run_id) if self._github is not None else []
        for number, token in enumerate(tokens, start=1):
            held["GitHub token (read)" if number == 1 else f"GitHub token (read, {number})"] = token
        return held

    async def _planning(self, spec: CheckpointInput) -> CheckpointResult:
        """Commit what each clone holds and push its work branch (module docstring); record a step if any."""
        if spec.allowed_paths and (refused := await refuse_outside(spec, self._runner, self._reporter)) is not None:
            return refused  # a session limited to paths (AI edit's `.fact/**`) changed another: restored, not pushed
        clones = [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]
        stopped = {c.repo.full_name: files for c in clones if (files := await stopped_merge(c.git)) is not None}
        open_clones = [c for c in clones if c.repo.full_name not in stopped]
        retry = activity.info().attempt > 1 if activity.in_activity() else False
        pending = [c for c in open_clones if await self._dirty(spec, c.repo)]
        branches = [b for c in open_clones if (b := await self._branch(spec, c.repo)) is not None]
        pushed = set(spec.pushed_heads)
        if (
            not stopped
            and not pending
            and not any(retry or (b.head not in pushed and not b.on_default and b.head != b.remote) for b in branches)
        ):
            dirty = [repo.full_name for repo in spec.repos if await self._dirty(spec, repo)]
            return CheckpointResult(dirty=dirty, heads={b.repo.full_name: b.head for b in branches})
        inputs = {"mode": "planning"}
        async with self._reporter.step(
            spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs
        ) as step:
            try:
                result = await self._push_work(spec, open_clones, stopped, step)
            except PushError as exc:
                if not last_attempt():
                    raise
                warning = f"warning: the planning checkpoint failed, the run goes on: {exc}"
                step.log(warning)
                step.finish(StepOutcome.FAILED_ERROR, warning, outputs={"warning": warning})
                result = CheckpointResult(recorded=True, warning=warning)
        dirty = [repo.full_name for repo in spec.repos if await self._dirty(spec, repo)]
        return result.model_copy(update={"dirty": dirty, "heads": await branch_heads(self._runner, spec.handle)})

    async def _push_work(
        self, spec: CheckpointInput, clones: list[Clone], stopped: dict[str, list[str]], step: StepContext
    ) -> CheckpointResult:
        """Commit each clone's changes, push each work branch with commits to push, and list what they change."""
        async with self._push_token(spec.run_id, list(spec.handle.repos), step) as token:
            return await self._push_work_with(spec, clones, stopped, step, token)

    async def _push_work_with(
        self,
        spec: CheckpointInput,
        clones: list[Clone],
        stopped: dict[str, list[str]],
        step: StepContext,
        token: str | None,
    ) -> CheckpointResult:
        for name, files in stopped.items():
            step.log(
                f"## {name}: a merge of the default branch is still in progress ({', '.join(files)}): nothing pushed"
            )
        pushed: dict[str, str] = {}
        changes: list[dict[str, str]] = []
        known = set(spec.pushed_heads)
        held = self._run_held(spec.run_id)
        for clone in clones:
            started = time.monotonic()
            if await commit_pending(clone.git, step.log):
                step.log(f"committed in {took(started)}")
            branch = await self._branch(spec, clone.repo)
            if branch is None:
                continue
            if branch.head not in known and not branch.on_default:
                step.log(f"## {branch.repo.full_name}: {branch.name} at {branch.head[:12]}")
                try:
                    pushed[branch.repo.full_name] = await push_branch(
                        branch.git,
                        branch.name,
                        url=self._runner.remote_url(branch.repo.full_name),
                        default_branch=branch.repo.default_branch,
                        token=token,
                        log=step.log,
                        held=held,
                        found=step.pushed_secrets.extend,
                    )
                except PushRejectedError as exc:
                    foreign = f"{branch.repo.full_name}: {exc}; the branch was taken over"
                    step.log(foreign)
                    step.finish(StepOutcome.NEEDS_HUMAN, foreign, outputs={"pushed": pushed, "foreign": foreign})
                    return CheckpointResult(pushed=pushed, recorded=True, foreign=foreign)
                except PushSecretError as exc:
                    return secret_refused(branch.repo.full_name, exc, pushed, step)
            started = time.monotonic()
            changes += await work_changes(clone.git, clone.repo.full_name, clone.repo.default_branch)
            step.log(f"read the work branch's changes in {took(started)}")
        heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in pushed.items())
        outputs: dict[str, object] = {"pushed": pushed, "changes": changes}
        if stopped:
            listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in stopped.items())
            conflict = f"a merge of the default branch stopped on a conflict, resolve it and commit: {listed}"
            step.log(conflict)
            summary = f"{conflict}; pushed {heads}" if heads else f"{conflict}; nothing pushed"
            step.finish(StepOutcome.FAILED_ERROR, summary, outputs={**outputs, "conflict": stopped})
            return CheckpointResult(pushed=pushed, recorded=True, conflict=conflict, work_files=len(changes))
        step.finish(StepOutcome.PASSED, f"pushed {heads or 'nothing new'}", outputs=outputs)
        return CheckpointResult(pushed=pushed, recorded=True, work_files=len(changes))

    def _clone(self, spec: CheckpointInput | LandPlanInput, repo: RepoCheckout) -> Clone | None:
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return None
        return Clone(repo=repo, git=WorkspaceGit(self._runner, spec.handle, worktree))

    async def _dirty(self, spec: CheckpointInput, repo: RepoCheckout) -> bool:
        """Whether the clone holds uncommitted changes; an unreadable status counts as dirty, losing nothing."""
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return False
        code, lines = await WorkspaceGit(self._runner, spec.handle, worktree)("status", "--porcelain")
        return code != 0 or any(line.strip() for line in lines)

    async def _branch(self, spec: CheckpointInput, repo: RepoCheckout) -> Branch | None:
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
        return Branch(repo=repo, name=name, git=git, head=head, remote=remote, on_default=on_default)

    @asynccontextmanager
    async def _push_token(self, run_id: str, full_names: list[str], step: StepContext) -> AsyncIterator[str | None]:
        """Yield a write token for the block's pushes, revoked when it ends, pushed or not; None without `github`."""
        if self._github is None:
            yield None
            return
        started = time.monotonic()
        token = await self._github.token(run_id, full_names, "write")
        step.log(f"got the push's token in {took(started)}")
        try:
            yield token
        finally:
            started = time.monotonic()
            await revoke_push_token(self._github, token, step)
            step.log(f"revoked the push's token in {took(started)}")
