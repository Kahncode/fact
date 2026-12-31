"""
The git of a planning session's commit (`docs/spec/planning-sessions.md`, The planner) in its clone, before its PRs.

`commit_pending` commits what the clone holds, `fetch_default` brings `origin/<default branch>` up to date and
`merge_default` merges it into the work branch (a conflict stays in progress for the agent: `stopped_merge`).
`adds_nothing` says whether the work branch, merged, still changes anything against the default branch, and
`delete_remote_branch` removes a work branch with nothing to land. The commands that get the write token name the run's
repository by its URL, never `origin` (`git_push`, module docstring). The work branch itself is pushed fast-forward
(`git_push.push_branch`), never rewritten and never forced; it reaches the default branch only through a PR whose files
fact reads from GitHub (`fact.worker.activities.plan_pr`): nothing here pushes a default branch.
"""

from collections.abc import Callable

from fact.worker.git_push import refuse_unsafe_clone, run_logged
from fact.worker.git_token import push_env, redactor
from fact.worker.large_files import LargeFile, unstage_large
from fact.worker.push_errors import PushError
from fact.worker.runners.base import RunnerError
from fact.worker.workspace_git import WorkspaceGit

# A planning session (`docs/spec/planning-sessions.md`, The planner): its work reaches the default branch at its commit.
PLANNING_COMMIT_MESSAGE = "docs: planning checkpoint"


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


async def commit_pending(
    git: WorkspaceGit, log: Callable[[str], None], message: str = PLANNING_COMMIT_MESSAGE
) -> tuple[bool, list[LargeFile]]:
    """
    Commit whatever the clone holds uncommitted (staged, unstaged, untracked), without hooks.

    Return whether it did, and the files too large for GitHub it left out, which the caller warns of
    (`fact.worker.large_files`). `message` is the commit's: a planning checkpoint's by default, or a writing step's
    uncommitted work (`CheckpointInput.wip`).
    """
    try:
        if not await git.lines("status", "--porcelain"):
            return False, []
        await git.lines("add", "--all")
        left_out = await unstage_large(git)
        if left_out and await git.ok("diff", "--cached", "--quiet"):
            return False, left_out
        log(f"$ git commit --no-verify -m {message!r}")
        for line in await git.lines("commit", "--no-verify", "--quiet", "-m", message):
            log(line)
    except RunnerError as exc:
        raise PushError(str(exc)) from exc
    return True, left_out


async def fetch_default(
    git: WorkspaceGit, url: str, default_branch: str, token: str | None, log: Callable[[str], None]
) -> None:
    """
    Bring `origin/<default branch>` up to date from `url`, the run's repository.

    Refuses a clone whose `origin` is not `url` or whose config could take the token over (`refuse_unsafe_clone`).
    """
    await refuse_unsafe_clone(git, url, f"fetch {default_branch!r}")
    ref = f"+refs/heads/{default_branch}:refs/remotes/origin/{default_branch}"
    await run_logged(git, ["fetch", "--no-tags", url, ref], push_env(token), log, redactor(token))


async def fetch_branch(git: WorkspaceGit, url: str, branch: str, token: str | None, log: Callable[[str], None]) -> None:
    """Bring `origin/<branch>` up to date from `url`, or remove it when the remote has no such branch."""
    await refuse_unsafe_clone(git, url, f"fetch {branch!r}")
    ref = f"refs/remotes/origin/{branch}"
    if await _on_remote(git, url, branch, token):
        await run_logged(
            git, ["fetch", "--no-tags", url, f"+refs/heads/{branch}:{ref}"], push_env(token), log, redactor(token)
        )
    else:
        await git("update-ref", "-d", ref)  # none is fine


async def _on_remote(git: WorkspaceGit, url: str, branch: str, token: str | None) -> bool:
    env, redact = push_env(token), redactor(token)
    code, lines = await git("ls-remote", "--heads", url, f"refs/heads/{branch}", env=env, redact=redact)
    if code != 0:
        msg = f"git ls-remote failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)
    return any(line.strip() for line in lines)


async def adds_nothing(git: WorkspaceGit, default_branch: str) -> bool:
    """
    Whether HEAD's tree is `origin/<default branch>`'s: the work, merged with the default branch, adds nothing.

    Only spares a PR with nothing in it: what the work changes is read from GitHub, never from here.
    """
    return await git.ok("diff", "--quiet", f"refs/remotes/origin/{default_branch}", "HEAD")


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
    git: WorkspaceGit, branch: str, *, url: str, token: str | None, log: Callable[[str], None]
) -> bool:
    """
    Delete `branch` on `url`, the run's repository, when it is there; whether it was.

    Never the default branch: the caller names a work branch. Refuses a clone whose `origin` is not `url` or whose
    config could take the token over (`refuse_unsafe_clone`).
    """
    await refuse_unsafe_clone(git, url, f"delete {branch!r}")
    if not await _on_remote(git, url, branch, token):
        return False
    args = ["push", "--no-verify", url, "--delete", f"refs/heads/{branch}"]
    await run_logged(git, args, push_env(token), log, redactor(token))
    await git("update-ref", "-d", f"refs/remotes/origin/{branch}")  # as a push to `origin` would; none is fine
    return True
