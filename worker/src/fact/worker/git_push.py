"""
Push a run's branch from its clone through `Runner.exec`: on the host (`LocalRunner`) or in its container (`docker`).

The push runs `git lfs push <url> <branch>` first, then `git push --no-verify <url> <branch>`: LFS objects upload
explicitly, so the repository's pre-push hooks (where `git lfs` would otherwise upload) never run. A project's checks
belong in `pre-commit` hooks or check steps.

`<url>` is the URL fact cloned the repository from, `https://github.com/<owner>/<repo>.git` (the runner's
`remote_url`), never a remote's name: an agent can repoint `remote.origin.url` at another repository the write token
covers, or at a local path or an ssh URL whose transport starts a program it chose. So every command that gets the
token names that URL, and first checks that the clone's `remote.origin.url` is exactly it, refusing the clone
otherwise: the `refs/remotes/origin/*` fact reads afterwards (`fetch_default` writes `origin/<default branch>`,
`push_branch` updates `origin/<branch>` once pushed) then stand for the run's own repository.

The write token reaches the two commands only through their environment: as `GITHUB_TOKEN` (which the credential helper
fact passes on the `docker` pool reads, and which keeps the runner from adding its read token) and as an
`http.<url>.extraHeader` for `https://github.com/` in `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n`. It is never in argv, never
written to a git config file, and is redacted from every output line handed to the caller. The commands run git as
the runner's `fact_git` says (`fact.worker.workspace_git`), so nothing of the agent's sees the token, and the caller
revokes it once its pushes end (`fact.worker.activities.plan_push`).

`-c` cannot take back every setting of the clone's `.git/config` (a URL-specific `http.<url>.sslVerify`, any
`lfs.customtransfer.<name>.path`), so before the token reaches git every command that gets it (`push_branch`, and the land step's
`plan_land.fetch_default` and `plan_land.delete_remote_branch`) refuses a clone whose `origin` is not the expected URL,
or whose own config holds a setting that starts a program (`remote.<name>.receivepack`/`uploadpack`,
`core.sshCommand`, even though the URL is https), redirects the transport or weakens TLS while git or `git lfs` holds
the token (`refuse_unsafe_clone`).

A planning session's work branch is pushed with `push_branch` too, fast-forward only; its commit lands through
`fact.worker.plan_land`. fact never forces a push.

`run_git` runs git on the host, for the factory's own checkouts (`loader.py`), never for a run's clone.
"""

import base64
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType

from fact.core.secrets import Held
from fact.worker.push_check import PushCheckError, PushFinding, check_push
from fact.worker.runners.base import ExecExit, ExecLine, RunnerError
from fact.worker.runners.process import build_env, spawn, stream
from fact.worker.runners.sandbox_git import TOKEN_ENV
from fact.worker.workspace_git import WorkspaceGit

GIT_TIMEOUT = 600.0
REDACTED = "***"
GITHUB_URL = "https://github.com/"  # the write token's header goes to GitHub only
# how `git push --porcelain` reports a ref the remote refused, as not a fast-forward (`non-fast-forward`) or holding
# commits the clone lacks (`fetch first`); a hook or protection refusal says `[remote rejected]`
REJECTED = "\t[rejected]"
# sections of the clone's own config fact never pushes with: TLS, proxies and headers (`http`), URL rewrites (`url`),
# helpers (`credential`), other files (`include`, `includeif`), signing programs (`gpg`), and git-lfs's transfer
# agents and endpoints (`lfs`, but for what git-lfs writes there itself: `LFS_OWN`)
UNSAFE_SECTIONS = frozenset({"http", "url", "credential", "include", "includeif", "gpg", "lfs"})
UNSAFE_KEYS = frozenset(
    {"core.gitproxy", "core.askpass", "core.sshcommand", "push.gpgsign"}
)  # a program, or the signing one
# `receivepack`/`uploadpack` name the program a local or ssh transport starts
UNSAFE_REMOTE_KEYS = frozenset(
    {"proxy", "proxyauthmethod", "pushurl", "lfsurl", "lfspushurl", "vcs", "receivepack", "uploadpack"}
)
LFS_OWN = frozenset({"access", "locksverify"})  # `lfs.<url>.access`, `lfs.<url>.locksverify`, written by git-lfs
CLONE_SCOPES = frozenset({"local", "worktree"})  # the clone's `.git/config` and what it includes, `config.worktree`


class PushError(RuntimeError):
    """`git push`, `git lfs push` or a git query in the clone failed."""


class PushRefusedError(PushError):
    """The branch must not be pushed, such as the repository's default branch."""


class PushSecretError(PushError):
    """
    The pushed commits hold a secret the runner holds (`fact.worker.push_check`): nothing was pushed.

    The commits stay in the clone. The message names each commit, file and line and the secret by name, never its value.
    """

    def __init__(self, branch: str, findings: Sequence[PushFinding]) -> None:
        listed = "; ".join(str(finding) for finding in findings)
        super().__init__(
            f"refusing to push {branch!r}: its commits hold a secret fact holds ({listed}); nothing was pushed, the"
            " commits stay in the workspace: remove the secret from them by hand, and rotate it"
        )
        self.branch = branch
        self.findings = tuple(findings)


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


async def has_lfs(git: WorkspaceGit) -> bool:
    """
    Whether `git lfs` runs where the clone is.

    Without it nothing was ever cleaned into LFS there, so a branch made there has no LFS object to upload.
    """
    return await git.ok("lfs", "version")


def unsafe_setting(name: str) -> bool:
    """Whether a key of the clone's config (as `git config --name-only` prints it) may take the push over."""
    section, _, rest = name.partition(".")
    section, variable = section.lower(), rest.rpartition(".")[2].lower()
    if section == "lfs":
        return not (rest.lower() == "repositoryformatversion" or ("." in rest and variable in LFS_OWN))
    if section == "remote":
        return variable in UNSAFE_REMOTE_KEYS
    return section in UNSAFE_SECTIONS or f"{section}.{variable}" in UNSAFE_KEYS


async def unsafe_settings(git: WorkspaceGit) -> list[str]:
    """Return the keys of the clone's own config (with what it includes) that `unsafe_setting` refuses."""
    try:
        lines = await git.lines("config", "--list", "--name-only", "--show-scope", "--includes")
    except RunnerError as exc:
        raise PushError(str(exc)) from exc
    keys = (line.partition("\t") for line in lines)
    return sorted({name for scope, _, name in keys if scope in CLONE_SCOPES and unsafe_setting(name)})


async def origin_urls(git: WorkspaceGit) -> list[str]:
    """Return every `remote.origin.url` git reads in the clone (none when unset)."""
    code, lines = await git("config", "--get-all", "remote.origin.url")
    if code not in {0, 1}:  # 1: unset
        msg = f"git config remote.origin.url failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)
    return [line.strip() for line in lines if line.strip()] if code == 0 else []


async def refuse_unsafe_clone(git: WorkspaceGit, url: str, action: str) -> None:
    """
    Raise `PushRefusedError` before `action` hands git the token when the clone could send it elsewhere.

    That is when `remote.origin.url` is not exactly `url`, the repository fact cloned (an agent could have pointed it
    at another repository, a local path or an ssh URL), or when the clone's config could take the push over.
    """
    if (found := await origin_urls(git)) != [url]:
        named = ", ".join(repr(u) for u in found) or "nothing"
        msg = (
            f"refusing to {action}: the clone's remote.origin.url is {named}, not the run's repository {url!r};"
            " set it back with `git remote set-url origin` to that URL"
        )
        raise PushRefusedError(msg)
    if unsafe := await unsafe_settings(git):
        msg = (
            f"refusing to {action}: the clone's git config sets {', '.join(unsafe)}, which could take the push"
            " and its token over; remove them from its .git/config"
        )
        raise PushRefusedError(msg)


async def run_logged(
    git: WorkspaceGit, args: list[str], env: dict[str, str], log: Callable[[str], None], redact: Callable[[str], str]
) -> None:
    log(f"$ git {' '.join(args)}")
    code, lines = await git(*args, env=env, redact=redact)
    for line in lines:
        log(line)
    if code != 0:
        msg = f"git {args[0]} {args[1]} failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)


async def push_branch(  # noqa: PLR0913 - the options are keyword-only
    git: WorkspaceGit,
    branch: str,
    *,
    url: str,
    default_branch: str,
    token: str | None,
    log: Callable[[str], None],
    held: Held = MappingProxyType({}),
    found: Callable[[Sequence[PushFinding]], None] | None = None,
) -> str:
    """
    Push `branch` to `url`, LFS objects first, without pre-push hooks; return the commit pushed.

    `url` is the run's repository, which the clone's `origin` must be (`refuse_unsafe_clone`); once pushed,
    `origin/<branch>` is set to the commit pushed. Refuses the default branch and a branch not checked out in the
    clone, and never forces: a push the remote refuses
    as not a fast-forward raises `PushRejectedError`, naming the remote's head; any other failure `PushError`. Output
    lines go to `log`, redacted. First the commits it would send are checked for secrets (`check_secrets`): one of
    `held` (by name to value; the write `token` is added) raises `PushSecretError`, betterleaks' findings alone go to
    `found` and the push goes on.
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
    await refuse_unsafe_clone(git, url, f"push {branch!r}")
    await check_secrets(git, branch, {**held, "GitHub token (push)": token} if token else held, log, found)
    env, redact = push_env(token), redactor(token)
    if await has_lfs(git):
        await run_logged(git, ["lfs", "push", url, branch], env, log, redact)
    else:
        log("git-lfs is not installed here: no LFS object to push")
    args = ["push", "--no-verify", "--porcelain", url, f"refs/heads/{branch}:refs/heads/{branch}"]
    log(f"$ git {' '.join(args)}")
    code, lines = await git(*args, env=env, redact=redact)
    for line in lines:
        log(line)
    if code != 0 and any(line.startswith("!") and REJECTED in line for line in lines):
        raise PushRejectedError(branch, await _remote_head(git, url, branch, env, redact))
    if code != 0:
        msg = f"git push failed ({code}): {' '.join(lines)[-1000:]}"
        raise PushError(msg)
    sha = await git.value("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
    try:  # a push to a URL leaves the remote-tracking ref alone, which the next checkpoint compares with
        await git.lines("update-ref", f"refs/remotes/origin/{branch}", sha)
    except RunnerError as exc:
        raise PushError(str(exc)) from exc
    return sha


async def check_secrets(
    git: WorkspaceGit,
    branch: str,
    held: Held,
    log: Callable[[str], None],
    found: Callable[[Sequence[PushFinding]], None] | None,
) -> None:
    """Check what a push of `branch` sends (`fact.worker.push_check`); log the time it took and what it found."""
    try:
        check = await check_push(git, branch, held)
    except PushCheckError as exc:
        msg = f"the pushed commits could not be checked for secrets, nothing was pushed: {exc}"
        raise PushError(msg) from exc
    log(f"checked the pushed commits for secrets in {check.seconds:.2f}s")
    for finding in check.held:
        log(f"a secret fact holds: {finding}")
    if check.held:
        raise PushSecretError(branch, check.held)
    for finding in check.rules:
        log(f"warning: betterleaks found a secret, pushed anyway: {finding}")
    if check.rules and found is not None:
        found(check.rules)


async def _remote_head(
    git: WorkspaceGit, url: str, branch: str, env: dict[str, str], redact: Callable[[str], str]
) -> str | None:
    """Return the commit `branch` is at on `url`, or None if it cannot be read."""
    code, lines = await git("ls-remote", url, f"refs/heads/{branch}", env=env, redact=redact)
    fields = lines[0].split() if code == 0 and lines else []
    return fields[0] if fields else None


async def ahead_of_default(git: WorkspaceGit, default_branch: str) -> bool:
    """Whether the clone's HEAD holds commits `origin/<default branch>` does not."""
    return not await git.ok("merge-base", "--is-ancestor", "HEAD", f"refs/remotes/origin/{default_branch}")
