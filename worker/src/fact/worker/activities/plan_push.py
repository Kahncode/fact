"""
The planning half of the push activities (`PushActivities` extends this class with the task branch's push).

`checkpoint` with `planning` is a planning run's checkpoint (`docs/spec/08-planning.md`, The planner): nothing reaches
the default branch before the session's commit. A session limited to paths (`allowed_paths`, AI edit's `.fact/**`) is
checked first, as any limited step's (`fact.worker.path_limit.refuse_outside`): a change outside restores the clones to
their heads at the turn's start and pushes nothing. It commits what each clone holds, then pushes each work branch
(`fact/<safe key>`, the run's task branch) as `PushActivities.checkpoint` pushes one, fast-forward only (a rejection is
a foreign head, as for any task branch), and records on its step what the work branch changes against the default
branch, each file with its diff (`outputs.changes`, `fact.worker.plan_changes`), the planning view's Spec tab. A clone
with the merge of a commit stopped on a conflict pushes nothing (`conflict`, until the agent commits the merge).

`land_plan` is the first part of a planning session's commit (`LandPlanInput`), as a `shell` step in stage `land`: each
clone commits what it holds, fetches its default branch and merges it into the work branch; a merge conflict pushes
nothing and stays in progress in the clone for the agent (`conflict`). Then each work branch that adds something to its
default branch is pushed (`pushed`), fast-forward only, for the PR that lands it (`fact.worker.activities.plan_pr`:
its files are checked against the planning paths from GitHub's list, never here), and one that adds nothing is deleted
on the remote. The work branch is never rewritten, nothing is forced, and no default branch is ever pushed. Landed
already, the work adds nothing, so committing again after a later failure pushes nothing.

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

from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager

from fact.core.activity_contract import LAND_PLAN
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.held_secrets import process_held
from fact.core.logging import get_logger
from fact.core.plan_inputs import LandPlanInput, LandPlanResult
from fact.core.types import RepoCheckout
from fact.worker.activities.push_common import (
    Branch,
    Clone,
    last_attempt,
    revoke_push_token,
    secret_refused,
)
from fact.worker.git_push import PushError, PushRejectedError, PushSecretError, push_branch
from fact.worker.path_limit import refuse_outside
from fact.worker.plan_changes import work_changes
from fact.worker.plan_land import (
    adds_nothing,
    commit_pending,
    delete_remote_branch,
    fetch_default,
    merge_default,
    stopped_merge,
)
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity

CHECKPOINT_STAGE = "checkpoint"
LAND_STAGE = "land"
log = get_logger(__name__)


class PlanPushActivities:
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
            return CheckpointResult(dirty=[repo.full_name for repo in spec.repos if await self._dirty(spec, repo)])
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
        return result.model_copy(update={"dirty": dirty})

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
            await commit_pending(clone.git, step.log)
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
            changes += await work_changes(clone.git, clone.repo.full_name, clone.repo.default_branch)
        heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in pushed.items())
        outputs: dict[str, object] = {"pushed": pushed, "changes": changes}
        if stopped:
            listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in stopped.items())
            conflict = f"a merge of the default branch stopped on a conflict, resolve it and commit: {listed}"
            step.log(conflict)
            summary = f"{conflict}; pushed {heads}" if heads else f"{conflict}; nothing pushed"
            step.finish(StepOutcome.FAILED_ERROR, summary, outputs={**outputs, "conflict": stopped})
            return CheckpointResult(pushed=pushed, recorded=True, conflict=conflict)
        step.finish(StepOutcome.PASSED, f"pushed {heads or 'nothing new'}", outputs=outputs)
        return CheckpointResult(pushed=pushed, recorded=True)

    @activity.defn(name=LAND_PLAN)
    async def land_plan(self, spec: LandPlanInput) -> LandPlanResult:
        """Merge the default branch into each work branch and push it for its PR (module docstring); records `land`."""
        clones = [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]
        async with (
            self._reporter.step(spec.run_id, LAND_STAGE, StepExecutor.SHELL, spec.attempt) as step,
            self._push_token(spec.run_id, list(spec.handle.repos), step) as token,
        ):
            result = await self._merge_all(clones, token, step)
            if result.problem is None:
                result = await self._push_work_branches(spec, clones, token, step)
            if result.problem is not None:
                step.log(result.problem)
                step.finish(StepOutcome.FAILED_ERROR, result.problem, outputs=result.model_dump(exclude={"problem"}))
                return result
            heads = ", ".join(f"{result.branches[name]} at {sha[:12]}" for name, sha in result.pushed.items())
            outputs = {"pushed": result.pushed, "branches": result.branches}
            step.finish(StepOutcome.PASSED, f"pushed {heads or 'nothing: the plan adds nothing'}", outputs=outputs)
        return result

    async def _merge_all(self, clones: list[Clone], token: str | None, step: StepContext) -> LandPlanResult:
        """Commit, fetch and merge the default branch in every clone; the conflicts, before anything is pushed."""
        conflicts: dict[str, list[str]] = {}
        for clone in clones:
            name, default = clone.repo.full_name, clone.repo.default_branch
            step.log(f"## {name}: merging {default}")
            stopped = await stopped_merge(clone.git)
            if stopped is None:
                await commit_pending(clone.git, step.log)
                await fetch_default(clone.git, self._runner.remote_url(name), default, token, step.log)
                stopped = await merge_default(clone.git, default, step.log)
            if stopped is not None:
                step.log(f"the merge of {default} stopped on a conflict: nothing pushed")
                conflicts[name] = stopped
        if not conflicts:
            return LandPlanResult()
        listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in conflicts.items())
        problem = f"the merge of the default branch stopped on a conflict, nothing was pushed: {listed}"
        return LandPlanResult(conflict=conflicts, problem=problem)

    async def _push_work_branches(
        self, spec: LandPlanInput, clones: list[Clone], token: str | None, step: StepContext
    ) -> LandPlanResult:
        """Push each work branch that adds something, fast-forward; delete one that adds nothing."""
        pushed: dict[str, str] = {}
        branches: dict[str, str] = {}
        held = self._run_held(spec.run_id)
        for clone in clones:
            name, default = clone.repo.full_name, clone.repo.default_branch
            url = self._runner.remote_url(name)
            branch = spec.handle.branches.get(name, clone.repo.branch)
            if await adds_nothing(clone.git, default):
                step.log(f"## {name}: the work adds nothing to {default}")
                if branch != default and await delete_remote_branch(
                    clone.git, branch, url=url, token=token, log=step.log
                ):
                    step.log(f"## {name}: deleted {branch}")
                continue
            step.log(f"## {name}: pushing {branch}")
            found = step.pushed_secrets.extend
            try:
                pushed[name] = await push_branch(
                    clone.git,
                    branch,
                    url=url,
                    default_branch=default,
                    token=token,
                    log=step.log,
                    held=held,
                    found=found,
                )
            except PushRejectedError as exc:
                problem = f"{name}: {exc}; the work branch was taken over, nothing was merged"
                return LandPlanResult(pushed=pushed, branches=branches, problem=problem)
            except PushSecretError as exc:
                problem = f"{name}: {exc}; nothing was merged"
                return LandPlanResult(pushed=pushed, branches=branches, problem=problem)
            branches[name] = branch
        return LandPlanResult(pushed=pushed, branches=branches)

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
        token = await self._github.token(run_id, full_names, "write")
        try:
            yield token
        finally:
            await revoke_push_token(self._github, token, step)
