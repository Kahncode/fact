"""
The planning half of the push activities (`PushActivities` extends this class with the task branch's push).

`checkpoint` with `planning` is a planning run's checkpoint (`docs/spec/planning-sessions.md`, The planner): nothing
reaches the default branch before the session's commit. A session limited to paths (`allowed_paths`, such as
`.fact/**`) is checked first, as any limited step's (`fact.worker.path_limit.refuse_outside`): a change outside restores
the clones to their heads at the turn's start and pushes nothing. A chat still discussing (`read_only`) may change none. It commits what each clone holds, then pushes each
work branch (the session's own, `fact/plan/<...>` for planning, never the task's branch) as `PushActivities.checkpoint` pushes one, fast-forward only (a
rejection is a foreign head, as for any task branch; a file over GitHub's size limit is `too_large`, never retried), and records on its step what the work branch changes against the
default branch, each file with its diff (`outputs.changes`, `fact.worker.plan_changes`), the planning view's Spec tab. A
clone with the merge of a commit stopped on a conflict pushes nothing (`conflict`, until the agent commits the merge).
It returns each clone's head once done (`heads`), with which the session tells a turn that changed nothing. Its log
gives the time of each part: the commit, the token, the secret check, LFS, the push and reading the changes.

`land_plan`, the first part of a planning session's commit, is in `fact.worker.activities.land_plan`.

What both halves share (the clones, the write token, what no push may carry) is `fact.worker.activities.plan_clones`.
"""

import time
from collections.abc import Sequence

from fact.core.enums import StepExecutor, StepOutcome
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.types import RepoCheckout
from fact.worker.activities.land_plan import LandPlanActivities
from fact.worker.activities.push_common import (
    Branch,
    Clone,
    last_attempt,
    push_checkpoint_branch,
)
from fact.worker.fact_change import fact_tree, spec_files
from fact.worker.git_push import took
from fact.worker.large_files import LargeFile, left_out_warning
from fact.worker.path_limit import refuse_outside
from fact.worker.plan_changes import FileChange, work_changes
from fact.worker.plan_land import commit_pending, stopped_merge
from fact.worker.push_errors import PushError
from fact.worker.reporting import StepContext
from fact.worker.workspace_git import WorkspaceGit, branch_heads
from temporalio import activity

CHECKPOINT_STAGE = "checkpoint"


class PlanPushActivities(LandPlanActivities):
    """The checkpoint of a planning run (module docstring)."""

    async def _planning(self, spec: CheckpointInput) -> CheckpointResult:
        """Commit what each clone holds and push its work branch (module docstring); record a step if any."""
        result = await self._checkpointed(spec)
        if spec.fact_home is None or result.warning is not None:
            return result
        return result.model_copy(update=await self._work_state(spec))

    async def _work_state(self, spec: CheckpointInput) -> dict[str, object]:
        """Read what a chat's work branches change now: its spec's files, and its home's `.fact/` (`CheckpointResult`)."""
        files, tree = 0, ""
        for clone in [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]:
            home, default = clone.repo.full_name == spec.fact_home, clone.repo.default_branch
            files += await spec_files(clone.git, default, home=home)
            tree = await fact_tree(clone.git, default) if home else tree
        return {"work_files": files, "fact_tree": tree}

    async def _checkpointed(self, spec: CheckpointInput) -> CheckpointResult:
        # `limited` to nothing at all while a chat discusses first
        if spec.limited and (refused := await refuse_outside(spec, self._runner, self._reporter)) is not None:
            return refused  # a session limited to paths (such as `.fact/**`) changed another: restored, not pushed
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
        left_out: dict[str, list[LargeFile]] = {}
        async with self._reporter.step(
            spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs
        ) as step:
            try:
                result = await self._push_work(spec, open_clones, stopped, step, left_out)
            except PushError as exc:
                if not last_attempt():
                    raise
                warning = f"warning: the planning checkpoint failed, the run goes on: {exc}"
                step.log(warning)
                step.finish(StepOutcome.FAILED_ERROR, warning, outputs={"warning": warning})
                result = CheckpointResult(recorded=True, warning=warning)
            for name, files in left_out.items():
                step.warn(left_out_warning(name, files))
        dirty = [r.full_name for r in spec.repos if await self._dirty(spec, r, left_out.get(r.full_name, []))]
        return result.model_copy(update={"dirty": dirty, "heads": await branch_heads(self._runner, spec.handle)})

    async def _push_work(
        self,
        spec: CheckpointInput,
        clones: list[Clone],
        stopped: dict[str, list[str]],
        step: StepContext,
        left_out: dict[str, list[LargeFile]],
    ) -> CheckpointResult:
        """Commit each clone's changes, push each work branch with commits to push, and list what they change."""
        async with self._push_token(spec.run_id, list(spec.handle.repos), step) as token:
            return await self._push_work_with(spec, clones, stopped, step, token, left_out)

    async def _push_work_with(  # noqa: PLR0913, PLR0917 - one checkpoint's clones, step and what it fills
        self,
        spec: CheckpointInput,
        clones: list[Clone],
        stopped: dict[str, list[str]],
        step: StepContext,
        token: str | None,
        left_out: dict[str, list[LargeFile]],
    ) -> CheckpointResult:
        for name, files in stopped.items():
            step.log(
                f"## {name}: a merge of the default branch is still in progress ({', '.join(files)}): nothing pushed"
            )
        pushed: dict[str, str] = {}
        changes: list[FileChange] = []
        known = set(spec.pushed_heads)
        held = self._run_held(spec.run_id)
        for clone in clones:
            started = time.monotonic()
            committed, large = await commit_pending(clone.git, step.log)
            if large:
                left_out[clone.repo.full_name] = large
            if committed:
                step.log(f"committed in {took(started)}")
            branch = await self._branch(spec, clone.repo)
            if branch is None:
                continue
            if branch.head not in known and not branch.on_default:
                url = self._runner.remote_url(branch.repo.full_name)
                ended = await push_checkpoint_branch(branch, pushed, step, url=url, token=token, held=held)
                if ended is not None:
                    return ended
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

    async def _dirty(self, spec: CheckpointInput, repo: RepoCheckout, left_out: Sequence[LargeFile] = ()) -> bool:
        """
        Whether the clone holds uncommitted changes; an unreadable status counts as dirty, losing nothing.

        The files a commit left out as too large (`left_out`) are not work it failed to commit.
        """
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            return False
        others = [f":(top,exclude,literal){file.path}" for file in left_out]
        args = ("--untracked-files=all", "--", ":(top)", *others) if others else ()
        code, lines = await WorkspaceGit(self._runner, spec.handle, worktree)("status", "--porcelain", *args)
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
