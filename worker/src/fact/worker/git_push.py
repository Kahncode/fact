"""
Push a run's branch from its clone through `Runner.exec`: on the host (`LocalRunner`) or in its container (`docker`).

The push runs `git lfs push origin <branch>` first, then `git push --no-verify origin <branch>`: LFS objects upload
explicitly, so the repository's pre-push hooks (where `git lfs` would otherwise upload) never run. A project's checks
belong in `pre-commit` hooks or check steps.

The write token reaches the two commands only through their environment: as `GITHUB_TOKEN` (which the `docker` pool's
credential helper reads, and which keeps the runner from adding its read token) and as an `http.<url>.extraHeader`
for `https://github.com/` in `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n`. It is never in argv, never
written to a git config file, and is redacted from every output line handed to the caller.

`land_on_default` is a planning session's commit (`docs/spec/08-planning.md`, The planner): it rebases the clone's
work branch onto the default branch and pushes it there, fetching and rebasing again when the remote refuses the push
as not a fast-forward; a rebase conflict pushes nothing and stays in progress for the agent. `commit_pending`,
`fetch_default`, `rebase_onto_default` and `touched_paths` prepare it, and `delete_remote_branch` removes the work
branch once it landed. Before the commit, a planning checkpoint pushes the work branch as any run's task branch; the
one exception to never forcing is that branch after the commit's rebase rewrote it (a conflict the agent resolved):
`push_branch(lease=...)` replaces it only while the remote still holds the head this run pushed there.

`run_git` runs git on the host, for the factory's own checkouts (`loader.py`), never for a run's clone.
"""

import base64
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from fact.worker.runners.base import ExecExit, ExecLine, RunnerError
from fact.worker.runners.docker import TOKEN_ENV
from fact.worker.runners.process import build_env, spawn, stream
from fact.worker.workspace_git import WorkspaceGit

GIT_TIMEOUT = 600.0
REDACTED = "***"
GITHUB_URL = "https://github.com/"  # the write token's header goes to GitHub only
# how `git push --porcelain` reports a ref the remote refused, as not a fast-forward (`non-fast-forward`) or holding
# commits the clone lacks (`fetch first`); a hook or protection refusal says `[remote rejected]`
REJECTED = "\t[rejected]"


class PushError(RuntimeError):
    """`git push`, `git lfs push` or a git query in the clone failed."""


class PushRefusedError(PushError):
    """The branch must not be pushed, such as the repository's default branch."""


class PushRejectedError(PushError):
    """
    The remote refused the push as not a fast-forward: its branch holds commits the clone does not build on.

    fact never force-pushes, so that is someone else's push (a foreign head), never a failure to retry.
    `remote_head` is the commit the remote branch is at, when it could be read.
    """

    def __init__(self, branch: str, remote_head: str | None) -> None:
        at = f"`{remote_head}`" if remote_head else "a commit this run did not push"
        super().__init__(f"the remote refused {branch!r} as not a fast-forward: it is at {at}")
        self.branch = branch
        self.remote_head = remote_head


def auth_header(token: str) -> str:
    """Build the header GitHub accepts for an installation token over HTTPS."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
    return f"Authorization: Basic {basic}"


def redactor(token: str | None) -> Callable[[str], str]:
    """Hide the token, raw or inside its Basic header, from a line of output."""
    secrets = [] if not token else [token, auth_header(token).rpartition(" ")[2]]

    def redact(text: str) -> str:
        for secret in secrets:
            text = text.replace(secret, REDACTED)
        return text

    return redact


def push_config(url: str, token: str | None) -> dict[str, str]:
    """
    Environment for `git push`: the token as an `http.<url>.extraHeader`, and no credential helper or prompt.

    The token normally authenticates on its own. If GitHub rejects it, clearing the helpers and askpass (including
    the `GIT_ASKPASS` that VS Code's terminal sets) makes the push fail, instead of prompting or pushing as the user.
    """
    entries = [("core.askPass", ""), ("credential.helper", "")]  # an empty value resets the helper list
    if token:
        entries.append((f"http.{url}.extraHeader", auth_header(token)))
    env = {"GIT_CONFIG_COUNT": str(len(entries)), "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""}
    for i, (key, value) in enumerate(entries):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


async def run_git(
    args: list[str], cwd: Path, env: Mapping[str, str] | None = None, redact: Callable[[str], str] = str
) -> tuple[int, list[str]]:
    """Run `git <args>` and return its exit code and its merged output lines, each passed through `redact`."""
    proc = await spawn(["git", *args], cwd, build_env({"GIT_TERMINAL_PROMPT": "0", **(env or {})}))
    lines: list[str] = []
    code = -1
    async for item in stream(proc, GIT_TIMEOUT):
        if isinstance(item, ExecLine):
            lines.append(redact(item.text))
        elif isinstance(item, ExecExit):
            code = item.exit_code
    return code, lines


def push_env(token: str | None) -> dict[str, str]:
    """Environment of the push commands: the write token, and no credential prompt."""
    env = push_config(GITHUB_URL, token)
    if token:
        env[TOKEN_ENV] = token
    return env


async def current_branch(git: WorkspaceGit) -> str:
    """Return the branch checked out in the clone; `PushError` on a detached HEAD."""
    try:
        return await git.value("symbolic-ref", "--quiet", "--short", "HEAD")
    except RunnerError as exc:
        raise PushError(str(exc)) from exc


async def _has_lfs(git: WorkspaceGit) -> bool:
    """
    Whether `git lfs` runs where the clone is.

    Without it nothing was ever cleaned into LFS there, so a branch made there has no LFS object to upload.
    """
    return await git.ok("lfs", "version")


async def _run(
    git: WorkspaceGit, args: list[str], env: dict[str, str], log: Callable[[str], None], redact: Callable[[str], str]
) -> None:
    log(f"$ git {' '.join(args)}")
    code, lines = await git(*args, env=env, redact=redact)
    for line in lines:
        log(line)
    if code != 0:
        msg = f"git {args[0]} {args[1]} failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)


async def push_branch(  # noqa: PLR0913 - `lease` is a planning work branch's alone
    git: WorkspaceGit,
    branch: str,
    *,
    default_branch: str,
    token: str | None,
    log: Callable[[str], None],
    lease: str | None = None,
) -> str:
    """
    Push `branch` to the clone's `origin`, LFS objects first, without pre-push hooks; return the commit pushed.

    Refuses the default branch and a branch not checked out in the clone, and never forces: a push the remote refuses
    as not a fast-forward raises `PushRejectedError`, naming the remote's head; any other failure `PushError`. Output
    lines go to `log`, redacted. `lease`: replace the remote branch only while it is at that commit (a planning work
    branch this run pushed, which its commit's rebase rewrote; module docstring).
    """
    if branch == default_branch:
        msg = f"refusing to push {branch!r}: it is the repository's default branch"
        raise PushRefusedError(msg)
    if not branch.strip() or branch.startswith("-"):
        msg = f"refusing to push invalid branch name {branch!r}"
        raise PushRefusedError(msg)
    checked_out = await current_branch(git)
    if checked_out != branch:
        msg = f"the clone is on {checked_out!r}, not the run's branch {branch!r}"
        raise PushRefusedError(msg)
    env, redact = push_env(token), redactor(token)
    if await _has_lfs(git):
        await _run(git, ["lfs", "push", "origin", branch], env, log, redact)
    else:
        log("git-lfs is not installed here: no LFS object to push")
    args = ["push", "--no-verify", "--porcelain", "origin", f"refs/heads/{branch}:refs/heads/{branch}"]
    if lease is not None:
        args.insert(2, f"--force-with-lease=refs/heads/{branch}:{lease}")
    log(f"$ git {' '.join(args)}")
    code, lines = await git(*args, env=env, redact=redact)
    for line in lines:
        log(line)
    if code != 0 and any(line.startswith("!") and REJECTED in line for line in lines):
        raise PushRejectedError(branch, await _remote_head(git, branch, env, redact))
    if code != 0:
        msg = f"git push failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)
    return await git.value("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")


async def _remote_head(git: WorkspaceGit, branch: str, env: dict[str, str], redact: Callable[[str], str]) -> str | None:
    """Return the commit `origin`'s `branch` is at, or None if it cannot be read."""
    code, lines = await git("ls-remote", "origin", f"refs/heads/{branch}", env=env, redact=redact)
    fields = lines[0].split() if code == 0 and lines else []
    return fields[0] if fields else None


@dataclass(frozen=True)
class Landed:
    """What `land_on_default` did: the commit the default branch is at now, or the files a rebase conflict left."""

    head: str | None = None
    conflict: list[str] = field(default_factory=list)


# A planning session (`docs/spec/08-planning.md`, The planner): its commits land on the default branch at its commit.
PLANNING_COMMIT_MESSAGE = "docs: planning checkpoint"
PLANNING_PUSH_ATTEMPTS = 5  # each rejected push fetches, rebases and pushes again, up to this many pushes


async def rebase_conflict(git: WorkspaceGit) -> list[str] | None:
    """
    Return the files left unmerged when a rebase is stopped in the clone; None without one.

    A rebase in progress holds `rebase-merge/` (or `rebase-apply/`) in the git directory; `REBASE_HEAD` is no sign, as
    git leaves it after the rebase ends. `hash-object` reads the folder's `head-name`, failing when there is none.
    """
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
    await _run(git, ["fetch", "--no-tags", "origin", ref], push_env(token), log, redactor(token))


async def ahead_of_default(git: WorkspaceGit, default_branch: str) -> bool:
    """Whether the clone's HEAD holds commits `origin/<default branch>` does not."""
    return not await git.ok("merge-base", "--is-ancestor", "HEAD", f"refs/remotes/origin/{default_branch}")


async def touched_paths(git: WorkspaceGit, default_branch: str) -> list[str]:
    """
    Every path a commit of HEAD not on `origin/<default branch>` touches, renames as their two paths.

    Each commit's own paths, and the whole change since the merge base too, so a merge commit hides none.
    """
    base = f"refs/remotes/origin/{default_branch}"
    try:
        per_commit = await git.lines("log", "--no-renames", "--format=", "--name-only", f"{base}..HEAD")
        net = await git.lines("diff", "--no-renames", "--name-only", f"{base}...HEAD")
    except RunnerError as exc:
        raise PushError(str(exc)) from exc
    return sorted({*per_commit, *net})


async def rebase_onto_default(git: WorkspaceGit, default_branch: str, log: Callable[[str], None]) -> list[str] | None:
    """Rebase the clone's commits onto `origin/<default branch>`; return the files of a conflict it stopped on, else None."""
    log(f"$ git rebase origin/{default_branch}")
    code, lines = await git("rebase", "--no-verify", f"refs/remotes/origin/{default_branch}")
    for line in lines:
        log(line)
    if code == 0:
        return None
    conflict = await rebase_conflict(git)
    if conflict is None:
        msg = f"git rebase failed ({code}): {' '.join(lines)[-1000:]}"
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
    await _run(git, ["push", "--no-verify", "origin", "--delete", f"refs/heads/{branch}"], env, log, redact)
    return True


async def land_on_default(
    git: WorkspaceGit,
    default_branch: str,
    *,
    token: str | None,
    log: Callable[[str], None],
    attempts: int = PLANNING_PUSH_ATTEMPTS,
) -> Landed:
    """
    Rebase the clone's commits onto `origin/<default branch>` and push them to it, fetching and rebasing again on a rejection.

    The caller fetched the default branch first. A rebase that stops on a conflict pushes nothing and stays in progress for the agent to resolve: `Landed.conflict`
    names its files. Never forces; still rejected after `attempts` pushes, or any other failure, raises `PushError`.
    """
    env, redact = push_env(token), redactor(token)
    target = f"refs/heads/{default_branch}"
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            await fetch_default(git, default_branch, token, log)
        conflict = await rebase_onto_default(git, default_branch, log)
        if conflict is not None:
            return Landed(conflict=conflict)
        if await _has_lfs(git):
            await _run(git, ["lfs", "push", "origin", "HEAD"], env, log, redact)
        args = ["push", "--no-verify", "--porcelain", "origin", f"HEAD:{target}"]
        log(f"$ git {' '.join(args)}")
        code, lines = await git(*args, env=env, redact=redact)
        for line in lines:
            log(line)
        if code == 0:
            head = await git.value("rev-parse", "--verify", "--quiet", "HEAD^{commit}")
            return Landed(head=head)
        if not any(line.startswith("!") and REJECTED in line for line in lines):
            msg = f"git push failed ({code}): {' '.join(lines)[-1000:]}"
            raise PushError(msg)
        log(f"{default_branch} moved on meanwhile: fetching and rebasing again")
    msg = f"the remote still refused {default_branch!r} as not a fast-forward after {attempts} pushes"
    raise PushError(msg)
