"""
A planning session's commit (`docs/spec/08-planning.md`, The planner): its work branch lands on the default branch.

`land_on_default` lands the clone's work branch, with the default branch merged into it (`merge_default`), as one
commit on top of the default branch (its tree, `git commit-tree HEAD^{tree} -p origin/<default>`); a push the remote
refuses as not a fast-forward fetches, merges and builds the commit again, and a merge conflict pushes nothing and stays
in progress for the agent. Work that adds nothing to the default branch pushes nothing, so landing again is a no-op.
`commit_pending`, `fetch_default`, `merge_default` and `touched_paths` (the net change) prepare it, and
`delete_remote_branch` removes the work branch once it landed. The work branch itself is never rewritten (a planning
checkpoint pushes it with `git_push.push_branch`, fast-forward only), and no push here forces.
"""

from collections.abc import Callable
from dataclasses import dataclass

from fact.worker.git_push import REJECTED, PushError, has_lfs, push_env, redactor, run_logged
from fact.worker.runners.base import RunnerError
from fact.worker.workspace_git import WorkspaceGit


@dataclass(frozen=True)
class Landed:
    """
    What `land_on_default` did: the commit the default branch is at now, or the files a merge conflict left.

    Neither: the work adds nothing to the default branch, and nothing was pushed.
    """

    head: str | None = None
    conflict: list[str] | None = None


# A planning session (`docs/spec/08-planning.md`, The planner): its work lands on the default branch at its commit.
PLANNING_COMMIT_MESSAGE = "docs: planning checkpoint"
PLANNING_PUSH_ATTEMPTS = 5  # each rejected push fetches, merges and pushes again, up to this many pushes


async def stopped_merge(git: WorkspaceGit) -> list[str] | None:
    """
    Return the files left unmerged when a merge (or a rebase) is stopped in the clone; None without one.

    A merge in progress holds `MERGE_HEAD`; a rebase in progress `rebase-merge/` (or `rebase-apply/`) in the git
    directory (`REBASE_HEAD` is no sign, as git leaves it after the rebase ends; `hash-object` reads the folder's
    `head-name`, failing when there is none).
    """
    if not await git.ok("rev-parse", "-q", "--verify", "MERGE_HEAD"):
        for folder in ("rebase-merge", "rebase-apply"):
            path = await git.value("rev-parse", "--git-path", f"{folder}/head-name")
            if await git.ok("hash-object", "--no-filters", path):
                break
        else:
            return None
    code, lines = await git("diff", "--name-only", "--diff-filter=U")
    return sorted({line.strip() for line in lines if line.strip()}) if code == 0 else []


async def commit_pending(git: WorkspaceGit, log: Callable[[str], None]) -> bool:
    """Commit whatever the clone holds uncommitted (staged, unstaged, untracked), without hooks; whether it did."""
    try:
        if not await git.lines("status", "--porcelain"):
            return False
        await git.lines("add", "--all")
        log(f"$ git commit --no-verify -m {PLANNING_COMMIT_MESSAGE!r}")
        for line in await git.lines("commit", "--no-verify", "--quiet", "-m", PLANNING_COMMIT_MESSAGE):
            log(line)
    except RunnerError as exc:
        raise PushError(str(exc)) from exc
    return True


async def fetch_default(git: WorkspaceGit, default_branch: str, token: str | None, log: Callable[[str], None]) -> None:
    """Bring `origin/<default branch>` up to date."""
    ref = f"+refs/heads/{default_branch}:refs/remotes/origin/{default_branch}"
    await run_logged(git, ["fetch", "--no-tags", "origin", ref], push_env(token), log, redactor(token))


async def touched_paths(git: WorkspaceGit, default_branch: str) -> list[str]:
    """
    Every path the clone's HEAD changes against `origin/<default branch>`, renames as their two paths: the net change.

    Run after `merge_default`, it is exactly what `land_on_default` lands: a file changed and reverted is not in it.
    """
    try:
        return await git.lines("diff", "--no-renames", "--name-only", f"refs/remotes/origin/{default_branch}", "HEAD")
    except RunnerError as exc:
        raise PushError(str(exc)) from exc


async def merge_default(git: WorkspaceGit, default_branch: str, log: Callable[[str], None]) -> list[str] | None:
    """
    Merge `origin/<default branch>` into the checked-out work branch; return the files of a conflict, else None.

    A conflict leaves the merge in progress, for the agent to resolve and commit; any other failure raises `PushError`.
    """
    log(f"$ git merge origin/{default_branch}")
    code, lines = await git("merge", "--no-edit", "--no-verify", f"refs/remotes/origin/{default_branch}")
    for line in lines:
        log(line)
    if code == 0:
        return None
    conflict = await stopped_merge(git)
    if conflict is None:
        msg = f"git merge failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)
    return conflict


async def delete_remote_branch(
    git: WorkspaceGit, branch: str, *, token: str | None, log: Callable[[str], None]
) -> bool:
    """Delete `branch` on `origin` when it is there (never the default branch: the caller names a work branch); whether it was."""
    env, redact = push_env(token), redactor(token)
    code, lines = await git("ls-remote", "--heads", "origin", f"refs/heads/{branch}", env=env, redact=redact)
    if code != 0:
        msg = f"git ls-remote failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)
    if not any(line.strip() for line in lines):
        return False
    await run_logged(git, ["push", "--no-verify", "origin", "--delete", f"refs/heads/{branch}"], env, log, redact)
    return True


async def _landing_commit(git: WorkspaceGit, default_branch: str, message: str) -> str | None:
    """Build the one commit to land: HEAD's tree on top of `origin/<default branch>`; None when the trees are the same."""
    base = f"refs/remotes/origin/{default_branch}"
    if await git.ok("diff", "--quiet", base, "HEAD"):
        return None
    try:
        return await git.value("commit-tree", "HEAD^{tree}", "-p", base, "-m", message)
    except RunnerError as exc:
        raise PushError(str(exc)) from exc


async def land_on_default(  # noqa: PLR0913 - the landing's own settings
    git: WorkspaceGit,
    default_branch: str,
    *,
    message: str,
    token: str | None,
    log: Callable[[str], None],
    attempts: int = PLANNING_PUSH_ATTEMPTS,
) -> Landed:
    """
    Land the clone's HEAD on `origin/<default branch>` as one commit (`message`), fast-forward, never forcing.

    The caller fetched and merged the default branch first (`merge_default`). A push refused as not a fast-forward
    fetches, merges and builds the commit again: a merge that stops on a conflict pushes nothing and stays in progress
    for the agent (`Landed.conflict`). Once pushed, the local work branch moves to the landed commit (local only), so
    landing again finds nothing to add. Still rejected after `attempts` pushes, or any other failure, raises `PushError`.
    """
    env, redact = push_env(token), redactor(token)
    target = f"refs/heads/{default_branch}"
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            await fetch_default(git, default_branch, token, log)
            conflict = await merge_default(git, default_branch, log)
            if conflict is not None:
                return Landed(conflict=conflict)
        sha = await _landing_commit(git, default_branch, message)
        if sha is None:
            log(f"nothing to land: the work adds nothing to {default_branch}")
            return Landed()
        if await has_lfs(git):
            await run_logged(git, ["lfs", "push", "origin", "HEAD"], env, log, redact)
        args = ["push", "--no-verify", "--porcelain", "origin", f"{sha}:{target}"]
        log(f"$ git {' '.join(args)}")
        code, lines = await git(*args, env=env, redact=redact)
        for line in lines:
            log(line)
        if code == 0:
            await run_logged(git, ["reset", "--hard", "--quiet", sha], {}, log, redact)
            return Landed(head=sha)
        if not any(line.startswith("!") and REJECTED in line for line in lines):
            msg = f"git push failed ({code}): {' '.join(lines)[-1000:]}"
            raise PushError(msg)
        log(f"{default_branch} moved on meanwhile: fetching and merging again")
    msg = f"the remote still refused {default_branch!r} as not a fast-forward after {attempts} pushes"
    raise PushError(msg)
