"""
The path limit of a step's checkpoint (`Agent(paths=...)`, `CheckpointInput.allowed_paths`; `read_only`: none).

Before anything is pushed, `refuse_outside` lists, in each clone, the paths the commits since the step's start
(`CheckpointInput.since`) touch (each commit's and the net change, renames as both paths) and the uncommitted and
untracked ones (ignored files aside). A path no glob matches (`fact.core.project_config.path_allowed`; with
`read_only`, any path; with `chat_paths`, any but the planning paths and the home's `.fact/`) fails a `checkpoint` step: every clone is reset to its head at the step's start and its
untracked files removed (`git reset --hard`, `git clean -fd`), so only the step's local commits go, never one the run
pushed (a clone whose commits since its start include a pushed one, from a long wait's checkpoint during the step, is
reset to the newest of them instead). It returns `outside` (paths per repository) and `refused`, and the caller
pushes nothing.

A read-only step also has the tree of each clone's files at its start (`CheckpointInput.since_trees`, from
`worktree_state`): a clone another step left with uncommitted changes counts only the files changed since that tree,
and a refused clone gets those files back after its reset (`git read-tree -u --reset`, then `git reset`: as they were,
unstaged), so the read-only step never takes away work that was not its own.

Before a long wait (`CheckpointInput.before_wait`) nothing is refused: `undo_outside` undoes only what the step
changed outside its paths (a read-only step: everything it changed, as above), so the checkpoint commits and pushes
the rest and the workspace can go (`docs/spec/runs.md`, Long waits).
"""

from collections.abc import Callable

from fact.core.enums import StepExecutor, StepOutcome
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.project_config import in_fact_dir, path_allowed, planning_path_allowed
from fact.core.types import WorkspaceHandle
from fact.worker.reporting import StepReporter
from fact.worker.runners.base import Runner, RunnerError
from fact.worker.workspace_git import WorkspaceGit

CHECKPOINT_STAGE = "checkpoint"
STATE_INDEX = "fact-worktree-state-index"  # the scratch index `worktree_state` hashes the files in, under `.git`


def _allows(spec: CheckpointInput, repo: str, path: str) -> bool:
    """Whether the step may change `path` of `repo`: a chat, the planning paths and its home's `.fact/` (`chat_paths`)."""
    if spec.read_only:
        return False
    if not spec.chat_paths:
        return path_allowed(path, spec.allowed_paths)
    return (repo == spec.fact_home and in_fact_dir(path)) or planning_path_allowed(path, spec.allowed_paths)


async def worktree_state(git: WorkspaceGit) -> str:
    """
    Return the tree of a clone's files as they are: committed, uncommitted and untracked, ignored files aside.

    Hashed in a scratch index (`STATE_INDEX`), so neither the clone's index nor its files change.
    """
    index = await git.value("rev-parse", "--git-path", STATE_INDEX)
    lines: list[str] = []
    for args in (("read-tree", "HEAD"), ("add", "--all"), ("write-tree",)):
        code, lines = await git(*args, env={"GIT_INDEX_FILE": index})
        if code != 0:
            msg = f"git {' '.join(args)} failed ({code}) in {git.worktree}: {' '.join(lines)[-500:]}"
            raise RunnerError(msg)
    return lines[-1].strip()  # `write-tree` prints the tree


async def worktree_states(runner: Runner, handle: WorkspaceHandle) -> dict[str, str]:
    """Return the tree of each clone's files (full name -> tree, `worktree_state`); a clone without a HEAD is left out."""
    states: dict[str, str] = {}
    for full_name, worktree in handle.repos.items():
        git = WorkspaceGit(runner, handle, worktree)
        if await git.ok("rev-parse", "--verify", "--quiet", "HEAD^{commit}"):
            states[full_name] = await worktree_state(git)
    return states


async def refuse_outside(spec: CheckpointInput, runner: Runner, reporter: StepReporter) -> CheckpointResult | None:
    """Restore every clone and record a failed checkpoint when the step touched a path outside; else None."""
    clones = [
        (repo, WorkspaceGit(runner, spec.handle, worktree))
        for repo in spec.repos
        if (worktree := spec.handle.repos.get(repo.full_name)) is not None
    ]
    outside: dict[str, list[str]] = {}
    trees = spec.since_trees if spec.read_only else {}
    for repo, git in clones:
        paths = await step_paths(git, spec.since.get(repo.full_name), trees.get(repo.full_name))
        if bad := [p for p in paths if not _allows(spec, repo.full_name, p)]:
            outside[repo.full_name] = bad
    if not outside:
        return None
    inputs = {"allowed_paths": spec.allowed_paths, "read_only": spec.read_only}
    async with reporter.step(spec.run_id, CHECKPOINT_STAGE, StepExecutor.SHELL, spec.attempt, inputs=inputs) as step:
        listed = "; ".join(f"{name}: {', '.join(paths)}" for name, paths in outside.items())
        if spec.read_only:
            refused = f"the read-only step changed the workspace, nothing was pushed: {listed}"
        else:
            allowed = ", ".join([*spec.allowed_paths, *([".fact/**"] if spec.chat_paths else [])])
            refused = f"the step touched paths outside the allowed paths ({allowed}), nothing was pushed: {listed}"
        step.log(refused)
        pushed = set(spec.pushed_heads)
        for repo, git in clones:
            name = repo.full_name
            await _restore(name, git, spec.since.get(name), pushed, step.log, trees.get(name))
        step.finish(StepOutcome.FAILED_ERROR, refused, outputs={"refused": outside})
    return CheckpointResult(recorded=True, refused=refused, outside=outside)


async def step_paths(git: WorkspaceGit, since: str | None, tree: str | None = None) -> list[str]:
    """
    Every path a step touched in a clone.

    Its commits since `since` (each one's and the net change, renames as both paths; none without `since`), and what
    it left uncommitted or untracked (ignored files aside). With `tree`, the clone's files at the step's start
    (`worktree_state`), the files only count where they differ from it.
    """
    quiet = ("-c", "core.quotePath=false")
    paths: set[str] = set()
    if since is not None:
        paths.update(await git.lines(*quiet, "log", "--no-renames", "--format=", "--name-only", f"{since}..HEAD"))
        paths.update(await git.lines(*quiet, "diff", "--no-renames", "--name-only", since, "HEAD"))
    if tree is not None:
        paths.update(await git.lines(*quiet, "diff", "--no-renames", "--name-only", tree, await worktree_state(git)))
        return sorted(paths)
    paths.update(await git.lines(*quiet, "diff", "--no-renames", "--name-only", "HEAD"))
    paths.update(await git.lines(*quiet, "ls-files", "--others", "--exclude-standard"))
    return sorted(paths)


async def _restore(  # noqa: PLR0913, PLR0917 - the clone, where to, and what to keep
    name: str, git: WorkspaceGit, since: str | None, pushed: set[str], log: Callable[[str], None], tree: str | None
) -> None:
    """
    Reset a clone to `since` (its HEAD without it) and remove its untracked files; never past a pushed commit.

    With `tree` (its files at the step's start), the files are put back as they were in it, unstaged.
    """
    target = await _reset_target(name, git, since, pushed, log)
    log(f"## {name}: restored to {target if target == 'HEAD' else target[:12]}")
    steps: list[tuple[str, ...]] = [("reset", "--hard", "--quiet", target), ("clean", "-fd", "--quiet")]
    if tree is not None and target == since:  # its files as the step found them, another step's uncommitted work
        steps += [("read-tree", "-u", "--reset", tree), ("reset", "--quiet")]
        log(f"## {name}: the files put back as the step found them ({tree[:12]})")
    for args in steps:
        for line in await git.lines(*args):
            log(line)


async def _reset_target(
    name: str, git: WorkspaceGit, since: str | None, pushed: set[str], log: Callable[[str], None]
) -> str:
    """Return where a clone's step changes are undone to: `since` (HEAD without it), or the newest pushed commit after."""
    target = since or "HEAD"
    if since is not None:
        try:
            made = await git.lines("rev-list", f"{since}..HEAD")  # newest first
        except RunnerError:
            made = []
        if newest := next((sha for sha in made if sha in pushed), None):  # a long wait's checkpoint pushed it
            log(f"## {name}: {newest[:12]}, since {since[:12]}, was pushed: the commits are left")
            target = newest
    return target


async def undo_outside(spec: CheckpointInput, runner: Runner) -> tuple[dict[str, list[str]], list[str]]:
    """
    Before a long wait (`CheckpointInput.before_wait`): undo what a limited step changed outside the allowed paths, keep the rest.

    A read-only step's changes are all undone, as `refuse_outside` does. A step limited to paths gets only the paths
    outside them back as they were (`_undo_paths`); its other changes stay, for the checkpoint to commit and push.
    Return the paths undone per repository, and the log.
    """
    outside: dict[str, list[str]] = {}
    lines: list[str] = []
    trees = spec.since_trees if spec.read_only else {}
    pushed = set(spec.pushed_heads)
    for repo in spec.repos:
        worktree = spec.handle.repos.get(repo.full_name)
        if worktree is None:
            continue
        name, git = repo.full_name, WorkspaceGit(runner, spec.handle, worktree)
        paths = await step_paths(git, spec.since.get(name), trees.get(name))
        bad = [p for p in paths if not _allows(spec, name, p)]
        if not bad:
            continue
        outside[name] = bad
        if spec.read_only:
            await _restore(name, git, spec.since.get(name), pushed, lines.append, trees.get(name))
        else:
            await _undo_paths(name, git, spec.since.get(name), pushed, bad, lines.append)
    return outside, lines


async def _undo_paths(  # noqa: PLR0913, PLR0917 - the clone, where to, and what to undo
    name: str, git: WorkspaceGit, since: str | None, pushed: set[str], paths: list[str], log: Callable[[str], None]
) -> None:
    """
    Put `paths` back as they were at `since` (or the newest pushed commit after it), committed or not; keep the rest.

    When the step's local commits touch one of them, they are undone first (`git reset --soft`), their changes kept
    in the files, so the checkpoint's WIP commit takes the step's other changes and no commit pushed holds the paths.
    """
    target = await _reset_target(name, git, since, pushed, log)
    log(f"## {name}: undoing what the step changed outside the allowed paths: {', '.join(paths)}")
    if target != "HEAD":
        quiet = ("-c", "core.quotePath=false")
        committed = set(await git.lines(*quiet, "log", "--no-renames", "--format=", "--name-only", f"{target}..HEAD"))
        if committed & set(paths):
            log(f"## {name}: the commits since {target[:12]} are undone, their other changes kept uncommitted")
            await git.lines("reset", "--soft", "--quiet", target)
    literal = [f":(literal){p}" for p in paths]
    await git.lines("rm", "-r", "-f", "-q", "--cached", "--ignore-unmatch", "--", *literal)
    await git.lines("clean", "-f", "-q", "--", *literal)
    kept = [f":(literal){p}" for p in paths if await git.ok("cat-file", "-e", f"{target}:{p}")]
    if kept:
        await git.lines("checkout", target, "--", *kept)
