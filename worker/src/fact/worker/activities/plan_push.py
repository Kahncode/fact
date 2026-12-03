"""
The planning half of the push activities (`PushActivities` extends this class with the task branch's push).

`checkpoint` with `planning` is a planning run's checkpoint (`docs/spec/08-planning.md`, The planner): nothing reaches
the default branch before the session's commit. It commits what each clone holds, then pushes each work branch
(`fact/<safe key>`, the run's task branch) as `PushActivities.checkpoint` pushes one, fast-forward only, and records on its step what the work branch
changes against the default branch, each file with its diff (`outputs.changes`, `fact.worker.plan_changes`), the
planning view's Spec tab. A clone with the rebase of a commit stopped on a conflict pushes nothing (`conflict`, until
the agent finishes it). A work branch that rebase rewrote (the agent resolved its conflict) is pushed with a lease on
the head this run pushed there, the one push that replaces a branch: a remote branch at any other head is foreign.

`land_plan` is a planning session's commit (`LandPlanInput`), as a `shell` step in stage `land`: each clone commits what
it holds, fetches its default branch and rebases onto it; a path the work changes outside the planning paths
(`planning_paths`) refuses the commit before any push (`refused`, naming the files), and a rebase conflict pushes
nothing and stays in progress in the clone for the agent (`conflict`). Then each repository with commits pushes
`HEAD:<default>`, fetching and rebasing again when the remote refuses it as not a fast-forward
(`git_push.land_on_default`), and every work branch is deleted. Landed already, it pushes nothing and only deletes
what is left of the work branches, so committing again after a later failure is safe.

`PlanPushActivities` also holds what both halves share: reading a clone's task branch, its status and the write token.
"""

from dataclasses import dataclass

from fact.core.activity_contract import (
    LAND_PLAN,
    CheckpointInput,
    CheckpointResult,
    LandPlanInput,
    LandPlanResult,
)
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.project_config import planning_path_allowed
from fact.core.types import RepoCheckout
from fact.worker.git_push import (
    PushError,
    PushRejectedError,
    ahead_of_default,
    commit_pending,
    delete_remote_branch,
    fetch_default,
    land_on_default,
    push_branch,
    rebase_conflict,
    rebase_onto_default,
    touched_paths,
)
from fact.worker.plan_changes import work_changes
from fact.worker.reporting import StepContext, StepReporter
from fact.worker.run_github import RunGitHub
from fact.worker.runners.base import Runner
from fact.worker.workspace_git import WorkspaceGit
from temporalio import activity

CHECKPOINT_STAGE = "checkpoint"
LAND_STAGE = "land"


class PlanPushActivities:
    """Without `github` the push gets no token: only a remote needing none (a local bare repository) takes it."""

    def __init__(self, runner: Runner, github: RunGitHub | None, reporter: StepReporter) -> None:
        self._runner = runner
        self._github = github
        self._reporter = reporter

    async def _planning(self, spec: CheckpointInput) -> CheckpointResult:
        """Commit what each clone holds and push its work branch (module docstring); record a step if any."""
        clones = [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]
        stopped = {c.repo.full_name: files for c in clones if (files := await rebase_conflict(c.git)) is not None}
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
        token = await self._write_token(spec.run_id, list(spec.handle.repos))
        for name, files in stopped.items():
            step.log(
                f"## {name}: a rebase onto the default branch is still in progress ({', '.join(files)}): nothing pushed"
            )
        pushed: dict[str, str] = {}
        changes: list[dict[str, str]] = []
        known = set(spec.pushed_heads)
        for clone in clones:
            await commit_pending(clone.git, step.log)
            branch = await self._branch(spec, clone.repo)
            if branch is None:
                continue
            if branch.head not in known and not branch.on_default:
                step.log(f"## {branch.repo.full_name}: {branch.name} at {branch.head[:12]}")
                try:
                    pushed[branch.repo.full_name] = await self._push_work_branch(branch, known, token, step)
                except PushRejectedError as exc:
                    foreign = f"{branch.repo.full_name}: {exc}; the branch was taken over"
                    step.log(foreign)
                    step.finish(StepOutcome.NEEDS_HUMAN, foreign, outputs={"pushed": pushed, "foreign": foreign})
                    return CheckpointResult(pushed=pushed, recorded=True, foreign=foreign)
            changes += await work_changes(clone.git, clone.repo.full_name, clone.repo.default_branch)
        heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in pushed.items())
        outputs: dict[str, object] = {"pushed": pushed, "changes": changes}
        if stopped:
            listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in stopped.items())
            conflict = f"a rebase onto the default branch stopped on a conflict, resolve it and continue: {listed}"
            step.log(conflict)
            summary = f"{conflict}; pushed {heads}" if heads else f"{conflict}; nothing pushed"
            step.finish(StepOutcome.FAILED_ERROR, summary, outputs={**outputs, "conflict": stopped})
            return CheckpointResult(pushed=pushed, recorded=True, conflict=conflict)
        step.finish(StepOutcome.PASSED, f"pushed {heads or 'nothing new'}", outputs=outputs)
        return CheckpointResult(pushed=pushed, recorded=True)

    @staticmethod
    async def _push_work_branch(branch: Branch, known: set[str], token: str | None, step: StepContext) -> str:
        """Push a work branch fast-forward only; one the commit's rebase rewrote, with a lease on the head pushed."""
        push = {"default_branch": branch.repo.default_branch, "token": token, "log": step.log}
        try:
            return await push_branch(branch.git, branch.name, **push)
        except PushRejectedError as exc:
            if exc.remote_head is None or exc.remote_head not in known:
                raise
            step.log(f"{branch.name} was rebased onto the default branch: replacing the head this run pushed")
            return await push_branch(branch.git, branch.name, **push, lease=exc.remote_head)

    @activity.defn(name=LAND_PLAN)
    async def land_plan(self, spec: LandPlanInput) -> LandPlanResult:
        """Land each clone's work branch on its default branch, then delete it (module docstring); records `land`."""
        clones = [c for repo in spec.repos if (c := self._clone(spec, repo)) is not None]
        inputs = {"planning_paths": spec.planning_paths}
        async with self._reporter.step(
            spec.run_id, LAND_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs
        ) as step:
            token = await self._write_token(spec.run_id, list(spec.handle.repos))
            result = await self._land_checked(spec, clones, token, step)
            if result.problem is not None:
                step.log(result.problem)
                step.finish(StepOutcome.FAILED_ERROR, result.problem, outputs=result.model_dump(exclude={"problem"}))
                return result
            for clone in clones:
                name = clone.repo.full_name
                branch = spec.handle.branches.get(name, clone.repo.branch)
                if branch != clone.repo.default_branch and await delete_remote_branch(
                    clone.git, branch, token=token, log=step.log
                ):
                    step.log(f"## {name}: deleted {branch}")
            heads = ", ".join(f"{name} at {sha[:12]}" for name, sha in result.landed.items())
            step.finish(StepOutcome.PASSED, f"landed {heads or 'nothing new'}", outputs={"landed": result.landed})
        return result

    async def _land_checked(
        self, spec: LandPlanInput, clones: list[Clone], token: str | None, step: StepContext
    ) -> LandPlanResult:
        """Commit, fetch, rebase and check every clone before any push, then push each to its default branch."""
        conflicts: dict[str, list[str]] = {}
        outside: dict[str, list[str]] = {}
        landing: list[Clone] = []
        for clone in clones:
            name, default = clone.repo.full_name, clone.repo.default_branch
            step.log(f"## {name}: onto {default}")
            stopped = await rebase_conflict(clone.git)
            if stopped is None:
                await commit_pending(clone.git, step.log)
                await fetch_default(clone.git, default, token, step.log)
                stopped = await rebase_onto_default(clone.git, default, step.log)
            if stopped is not None:
                step.log(f"a rebase onto {default} stopped on a conflict: nothing pushed")
                conflicts[name] = stopped
                continue
            paths = await touched_paths(clone.git, default)
            if bad := [p for p in paths if not planning_path_allowed(p, spec.planning_paths)]:
                outside[name] = bad
            elif await ahead_of_default(clone.git, default):
                landing.append(clone)
        if conflicts:
            listed = "; ".join(f"{name}: {', '.join(files) or 'see git status'}" for name, files in conflicts.items())
            problem = f"the rebase onto the default branch stopped on a conflict, nothing was pushed: {listed}"
            return LandPlanResult(conflict=conflicts, refused=outside, problem=problem)
        if outside:
            listed = "; ".join(f"{name}: {', '.join(paths)}" for name, paths in outside.items())
            allowed = ", ".join(spec.planning_paths) or "none"
            problem = f"the plan changes files outside the planning paths ({allowed}), nothing was pushed: {listed}"
            return LandPlanResult(refused=outside, problem=problem)
        return await self._push_landing(landing, token, step)

    @staticmethod
    async def _push_landing(landing: list[Clone], token: str | None, step: StepContext) -> LandPlanResult:
        """Push each checked clone to its default branch, retried on rejection; a new conflict stops there."""
        landed: dict[str, str] = {}
        for clone in landing:
            name, default = clone.repo.full_name, clone.repo.default_branch
            step.log(f"## {name}: pushing to {default}")
            done = await land_on_default(clone.git, default, token=token, log=step.log)
            if done.head is None:  # the default branch moved on meanwhile and the new rebase conflicts
                listed = f"{name}: {', '.join(done.conflict) or 'see git status'}"
                problem = f"the rebase onto the default branch stopped on a conflict: {listed}"
                if landed:
                    problem += f"; landed already: {', '.join(landed)}"
                return LandPlanResult(landed=landed, conflict={name: done.conflict}, problem=problem)
            landed[name] = done.head
        return LandPlanResult(landed=landed)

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

    async def _write_token(self, run_id: str, full_names: list[str]) -> str | None:
        if self._github is None:
            return None
        return await self._github.token(run_id, full_names, "write")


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
    """A clone of a planning run: its checkpoint pushes its work branch, its commit lands it on the default branch."""

    repo: RepoCheckout
    git: WorkspaceGit


def last_attempt() -> bool:
    """Whether this is the activity's last attempt under its retry policy (True outside an activity)."""
    if not activity.in_activity():
        return True
    info = activity.info()
    limit = info.retry_policy.maximum_attempts if info.retry_policy is not None else 0
    return limit > 0 and info.attempt >= limit
