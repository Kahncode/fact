"""
The runner's repository cache: a light workspace's repositories are worktrees of it, after a fetch, never fresh clones.

A light workspace (`WorkspaceSpec.light`: planning, onboarding) is prepared while a person waits, so its cost is a
fetch and a worktree (`docs/spec/16-decisions.md`, Interactive sessions resume fast). The cache holds one bare
repository per GitHub repository, `<owner>.<repo>.git` (on the local runner under `<data_dir>/repos/cache/`; on
`docker` in a volume mounted at `/repos` in each light container, one volume per set of repositories, so a run sees
only the repositories it may read). Each prepare:

1. makes the bare repository the first time (`git init --bare`, `origin` the GitHub URL, LFS smudging skipped, the
   per-worktree config on, and blobless with `blobless`, as onboarding's shallow clone was);
2. fetches `origin` (retried a few times: another run fetching the same cache holds its ref locks for a moment);
3. adds the run's worktree on its task branch, from `origin/<branch>` when pushed, else from the default branch, and
   gives it the commit identity in its own config (`git config --worktree`).

Worktrees share the cache's refs and remote, so a push or fetch in one is the cache's. The branch is the task's own,
and a task has one run at a time: `--force` takes it over from a worktree a torn-down workspace left registered (and
`git worktree prune` forgets those). Every command goes through `git`, the runner's own, which runs it on the host or
in the container and fails with `RunnerError`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import Protocol

from fact.core.types import RepoCheckout
from fact.worker.runners.base import RunnerError


class Git(Protocol):
    """Run `git <args>` in `cwd`, with a read token when `network`; its output, or `RunnerError` unless it exits 0."""

    async def __call__(self, args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str: ...


FETCH_ATTEMPTS = 3


def cache_name(full_name: str) -> str:
    """Return the bare repository's folder name in the cache: `<owner>.<repo>.git`."""
    owner, _, name = full_name.partition("/")
    return f"{owner}.{name}.git".lower()


@dataclass(frozen=True)
class CachedCheckout:
    """One repository of a light workspace: its bare repository in the cache and the run's worktree of it."""

    repo: RepoCheckout
    cache: PurePath
    worktree: PurePath
    url: str
    blobless: bool = False


async def _ok(git: Git, args: Sequence[str], cwd: PurePath, *, network: bool = False) -> bool:
    try:
        await git(args, cwd, network=network)
    except RunnerError:
        return False
    return True


async def _ensure(git: Git, checkout: CachedCheckout) -> None:
    """Make the bare repository unless it is there with this `origin`; idempotent, so two runs may race on it."""
    cache = checkout.cache
    if await _ok(git, ["--git-dir", str(cache), "config", "--get", "remote.origin.url"], cache.parent):
        return
    await git(["init", "--quiet", "--bare", str(cache)], cache.parent)
    settings = [
        ("remote.origin.url", checkout.url),
        ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
        ("extensions.worktreeConfig", "true"),
    ]
    if checkout.blobless:  # a partial clone: each blob fetched the first time a worktree reads it
        settings += [("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none")]
    for key, value in settings:
        await git(["config", key, value], cache)
    # `core.bare` moves to the bare repository's own worktree config, or every worktree would read it as bare
    await git(["config", "--worktree", "core.bare", "true"], cache)
    await _ok(git, ["config", "--local", "--unset", "core.bare"], cache)
    try:
        await git(["lfs", "install", "--local", "--skip-smudge"], cache)  # LFS files stay pointers
    except RunnerError as exc:
        msg = f"git LFS is missing where the workspace is prepared: install it from https://git-lfs.com ({exc})"
        raise RunnerError(msg) from exc


async def _fetch(git: Git, checkout: CachedCheckout) -> None:
    """Fetch `origin` into the cache; a run fetching the same cache meanwhile can hold a ref lock, so try again."""
    args = ["fetch", "--quiet", "--prune", "origin"]
    if checkout.blobless:
        args.insert(1, "--filter=blob:none")
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            await git(args, checkout.cache, network=True)
        except RunnerError:
            if attempt == FETCH_ATTEMPTS:
                raise
            continue
        return


async def check_out(git: Git, checkout: CachedCheckout, identity: tuple[str, str]) -> bool:
    """Fetch into the cache and add the run's worktree on the task branch; return whether the branch was pushed."""
    repo, cache, worktree = checkout.repo, checkout.cache, checkout.worktree
    await _ensure(git, checkout)
    await _fetch(git, checkout)
    await git(["worktree", "prune"], cache)
    resumed = await _ok(git, ["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{repo.branch}"], cache)
    start = f"origin/{repo.branch}" if resumed else f"origin/{repo.default_branch}"
    add = ["worktree", "add", "--quiet", "--no-track", "--force", "-B", repo.branch, str(worktree), start]
    await git(add, cache, network=True)  # a blobless cache fetches the blobs the checkout reads
    name, email = identity
    await git(["config", "--worktree", "user.name", name], worktree)
    await git(["config", "--worktree", "user.email", email], worktree)
    return resumed
