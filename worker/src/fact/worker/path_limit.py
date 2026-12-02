"""
The path limit of a step's checkpoint (`Agent(paths=...)`, `CheckpointInput.allowed_paths`).

Before anything is pushed, `refuse_outside` lists, in each clone, the paths the commits since the step's start
(`CheckpointInput.since`) touch (each commit's and the net change, renames as both paths) and the uncommitted and
untracked ones (ignored files aside). A path no glob matches (`fact.core.project_config.path_allowed`) fails a
`checkpoint` step: every clone is reset to its head at the step's start and its untracked files removed
(`git reset --hard`, `git clean -fd`), so only the step's local commits go, never one the run pushed (a clone whose
commits since its start include a pushed one, from a long wait's checkpoint during the step, is reset to the newest of
them instead). It returns `outside` (paths per repository) and
`refused`, and the caller pushes nothing.
"""

from collections.abc import Callable

from fact.core.activity_contract import CheckpointInput, CheckpointResult
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.project_config import path_allowed
from fact.worker.reporting import StepReporter
from fact.worker.runners.base import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit

CHECKPOINT_STAGE = "checkpoint"


async def refuse_outside(spec: CheckpointInput, runner: Runner, reporter: StepReporter) -> CheckpointResult | None:
    """Restore every clone and record a failed checkpoint when the step touched a path outside; else None."""
    clones = [
        (repo, WorkspaceGit(runner, spec.handle, worktree))
        for repo in spec.repos
        if (worktree := spec.handle.repos.get(repo.full_name)) is not None
    ]
    outside: dict[str, list[str]] = {}
    for repo, git in clones:
        paths = await step_paths(git, spec.since.get(repo.full_name))
        if bad := [p for p in paths if not path_allowed(p, spec.allowed_paths)]:
            outside[repo.full_name] = bad
    if not outside:
        return None
    inputs = {"allowed_paths": spec.allowed_paths}
    async with reporter.step(spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs) as step:
        listed = "; ".join(f"{name}: {', '.join(paths)}" for name, paths in outside.items())
        allowed = ", ".join(spec.allowed_paths)
        refused = f"the step touched paths outside its allowed paths ({allowed}), nothing was pushed: {listed}"
        step.log(refused)
        pushed = set(spec.pushed_heads)
        for repo, git in clones:
            await _restore(repo.full_name, git, spec.since.get(repo.full_name), pushed, step.log)
        step.finish(StepOutcome.FAILED_ERROR, refused, outputs={"refused": outside})
    return CheckpointResult(recorded=True, refused=refused, outside=outside)


async def step_paths(git: WorkspaceGit, since: str | None) -> list[str]:
    """
    Every path a step touched in a clone.

    Its commits since `since` (each one's and the net change, renames as both paths; none without `since`), and what
    it left uncommitted or untracked (ignored files aside).
    """
    quiet = ("-c", "core.quotePath=false")
    paths: set[str] = set()
    if since is not None:
        paths.update(await git.lines(*quiet, "log", "--no-renames", "--format=", "--name-only", f"{since}..HEAD"))
        paths.update(await git.lines(*quiet, "diff", "--no-renames", "--name-only", since, "HEAD"))
    paths.update(await git.lines(*quiet, "diff", "--no-renames", "--name-only", "HEAD"))
    paths.update(await git.lines(*quiet, "ls-files", "--others", "--exclude-standard"))
    return sorted(paths)


async def _restore(
    name: str, git: WorkspaceGit, since: str | None, pushed: set[str], log: Callable[[str], None]
) -> None:
    """Reset a clone to `since` (its HEAD without it) and remove its untracked files; never past a pushed commit."""
    target = since or "HEAD"
    if since is not None:
        try:
            made = await git.lines("rev-list", f"{since}..HEAD")  # newest first
        except RunnerError:
            made = []
        if newest := next((sha for sha in made if sha in pushed), None):  # a long wait's checkpoint pushed it
            log(f"## {name}: {newest[:12]}, since {since[:12]}, was pushed: its commits are left")
            target = newest
    log(f"## {name}: restored to {target if target == 'HEAD' else target[:12]}")
    for args in (("reset", "--hard", "--quiet", target), ("clean", "-fd", "--quiet")):
        for line in await git.lines(*args):
            log(line)
