"""
A chat's `.fact/` change, apart from its spec, in its clone (`docs/as-built/planning.md`, A `.fact/` change).

The work branch of a chat may hold both. `fact_tree` says what it changes of `.fact/`, for the chat's check and commit.
`build_spec` makes the commit the spec lands from: the work branch's files, with `.fact/` as the default branch has it,
in a scratch index, so neither the clone's index, its files nor the work branch change. It goes on a branch of its own
(`fact.core.tasks.spec_branch`), on top of what the remote already has there, so its push is never forced.
"""

from fact.worker.runners.base import RunnerError
from fact.worker.workspace_git import WorkspaceGit

FACT_DIR = ".fact"
DELETED = "deleted"  # `fact_tree` of a work branch that removes the folder
SPEC_INDEX = "fact-spec-index"  # the scratch index `build_spec` writes the tree in, under `.git`
SPEC_COMMIT_MESSAGE = "docs: the plan's spec"


async def fact_tree(git: WorkspaceGit, default_branch: str) -> str:
    """Return the tree of `.fact/` at HEAD when the work changes it against the default branch, else ""."""
    revs = f"refs/remotes/origin/{default_branch}...HEAD"
    if await git.ok("diff", "--quiet", revs, "--", FACT_DIR):
        return ""
    code, lines = await git("rev-parse", "--verify", "--quiet", f"HEAD:{FACT_DIR}")
    return lines[0].strip() if code == 0 and lines else DELETED


async def spec_files(git: WorkspaceGit, default_branch: str, *, home: bool) -> int:
    """Return how many files the work changes against the default branch; in the `home`, those of `.fact/` aside."""
    aside = [f":(exclude){FACT_DIR}"] if home else []
    revs = f"refs/remotes/origin/{default_branch}...HEAD"
    return len(await git.lines("diff", "--no-renames", "--name-only", revs, "--", ".", *aside))


async def build_spec(git: WorkspaceGit, branch: str, default_branch: str) -> bool:
    """
    Point the clone's `branch` at the spec HEAD holds without its `.fact/` changes; False when there is none.

    HEAD has the default branch merged in. The commit's parents are the default branch and the head `branch` has on the
    remote (`origin/<branch>`, fetched by the caller), when an earlier commit left one.
    """
    default = f"refs/remotes/origin/{default_branch}"
    tree = await _spec_tree(git, default)
    if tree == await git.value("rev-parse", f"{default}^{{tree}}"):
        return False
    left = f"refs/remotes/origin/{branch}"
    parents = ["-p", default, *(["-p", left] if await git.ok("rev-parse", "--verify", "--quiet", left) else [])]
    commit = await git.value("commit-tree", tree, *parents, "-m", SPEC_COMMIT_MESSAGE)
    await git.lines("update-ref", f"refs/heads/{branch}", commit)
    return True


async def _spec_tree(git: WorkspaceGit, default: str) -> str:
    """Return the tree of HEAD's files with `.fact/` as `default` has it."""
    index = await git.value("rev-parse", "--git-path", SPEC_INDEX)
    steps = [("read-tree", "HEAD"), ("rm", "-r", "-f", "-q", "--cached", "--ignore-unmatch", "--", FACT_DIR)]
    if await git.ok("rev-parse", "--verify", "--quiet", f"{default}:{FACT_DIR}"):
        steps.append(("read-tree", f"--prefix={FACT_DIR}/", f"{default}:{FACT_DIR}"))
    lines: list[str] = []
    for args in (*steps, ("write-tree",)):
        code, lines = await git(*args, env={"GIT_INDEX_FILE": index})
        if code != 0:
            msg = f"git {' '.join(args)} failed ({code}) in {git.worktree}: {' '.join(lines)[-500:]}"
            raise RunnerError(msg)
    return lines[-1].strip()  # `write-tree` prints the tree
