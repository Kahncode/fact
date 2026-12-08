"""
The runner's repository cache: a light workspace's repositories are clones of it, after a fetch, never fresh clones.

A light workspace (`WorkspaceSpec.light`: planning, onboarding) is prepared while a person waits, so its cost is a
fetch and a local clone (`docs/spec/16-decisions.md`, Interactive sessions resume fast). The cache holds one bare
repository per GitHub repository, `<owner>.<repo>.git` (on the local runner under `<data_dir>/repos/cache/`; on
`docker` in a volume, one per pool and set of repositories, so a run sees only the repositories it may read).

The cache is shared by every light run, so only fact writes it, in a step of its own with no agent session
(`refresh`: on the host for `local`, in a short-lived container of its own for `docker`, `docker_cache`); a run's
sandbox mounts it read-only (`docs/spec/09-runners-and-harnesses.md`, The repository cache is read-only to
sandboxes). Each refresh trusts nothing it finds there: it deletes the cache's `config` and alternates and empties
its `hooks/` (`CacheHost.reset`), makes the repository again (`git init --bare`, which writes a fresh config, or
makes it the first time), sets `origin`'s URL and refspec from the registered repository (blobless as before when the
cache was, or with `blobless` the first time), and fetches with hooks off (`core.hooksPath` the emptied `hooks/`),
retried a few times. Whether the cache is blobless is also recorded in a file the reset keeps (`BLOBLESS_FILE`), so
a refresh cut short never makes a blobless cache full.

Then `clone`, in the run's sandbox, reads the cache and writes only the run's own clone: `git clone --shared` (its
objects borrowed through `objects/info/alternates`, so nothing is copied), `origin` pointed at GitHub, the cache's
`origin/*` refs copied, LFS smudging skipped, the task branch checked out from `origin/<branch>` when pushed, else
from the default branch, and the commit identity set. The clone registers nothing in the cache: runs of one project
on `docker` share the cache and the same path, `/workspace/<repo>`, in their own containers (#318). A blobless clone
fetches the blobs its checkout reads from GitHub into its own objects. The cache only grows through fetches, and git
prunes an unreachable object only after two weeks, far longer than a light workspace lives.

A refresh deletes the config it and a clone read, so each refresh and each clone of one cache holds its OS file lock
on the host (`workspace_files.cache_lock`; on `docker` the volume's, `docker_cache.lock`), across worker processes:
they take turns, and a clone never reads a cache halfway through a refresh. On `docker` the runner holds the lock
while it runs the clone in the sandbox; a clone takes about a second, so the lock is exclusive.
"""

import asyncio
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Protocol

from fact.core.types import RepoCheckout
from fact.worker.runners.base import RunnerError, lfs_hooks
from fact.worker.runners.workspace_files import cache_lock, make_writable_and_retry


class Git(Protocol):
    """Run `git <args>` in `cwd`, with a read token when `network`; its output, or `RunnerError` unless it exits 0."""

    async def __call__(self, args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str: ...


class CacheHost(Protocol):
    """Where fact's own refresh of the cache runs: its git, and the reset of what git would read from the cache."""

    async def git(self, args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str: ...

    async def reset(self, cache: PurePath) -> None:
        """Delete the cache's `config` and alternates and make `hooks/` an empty folder, the cache's folder too."""


FETCH_ATTEMPTS = 3
REFSPEC = "+refs/heads/*:refs/remotes/origin/*"
BLOBLESS_FILE = "fact-blobless"  # fact's record that the cache is blobless, which `CacheHost.reset` keeps
RESET_FILES = ("config", "objects/info/alternates", "objects/info/http-alternates")
_PARTIAL = (("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none"))


def cache_name(full_name: str) -> str:
    """Return the bare repository's folder name in the cache: `<owner>.<repo>.git`."""
    owner, _, name = full_name.partition("/")
    return f"{owner}.{name}.git".lower()


@dataclass(frozen=True)
class CachedCheckout:
    """One repository of a light workspace: its bare repository in the cache and the run's clone of it."""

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


def hooks_off(cache: PurePath) -> list[str]:
    """`git` options that run no hook: `core.hooksPath` the cache's `hooks/`, which `CacheHost.reset` emptied."""
    return ["-c", f"core.hooksPath={cache / 'hooks'}"]


async def _get(host: CacheHost, file: PurePath, key: str) -> bool:
    return await _ok(host.git, ["config", "--file", str(file), "--get", key], file.parent.parent)


async def _record_blobless(host: CacheHost, cache: PurePath) -> None:
    await host.git(["config", "--file", str(cache / BLOBLESS_FILE), "fact.blobless", "true"], cache.parent)


async def _blobless(host: CacheHost, checkout: CachedCheckout) -> bool:
    """
    Whether the cache is blobless: the first fill's choice stays, as a blobless cache lacks blobs a full one needs.

    It is recorded in `BLOBLESS_FILE`, which `CacheHost.reset` keeps, before the reset deletes the config that also
    says it, so a refresh cut short between the two never makes a blobless cache full.
    """
    cache = checkout.cache
    if await _get(host, cache / BLOBLESS_FILE, "fact.blobless"):
        return True
    if not await _get(host, cache / "config", "remote.origin.url"):
        return checkout.blobless  # the first fill: recorded once the folder is made
    blobless = await _get(host, cache / "config", "remote.origin.partialclonefilter")
    if blobless:
        await _record_blobless(host, cache)
    return blobless


async def refresh(host: CacheHost, checkout: CachedCheckout) -> bool:
    """
    Reset the cache's repository to fact's known config and fetch `origin` into it; return whether it is blobless.

    The caller holds the cache's lock (`workspace_files.cache_lock`): refreshes of one cache take turns, so none
    reads or fetches while another has deleted its config.
    """
    cache = checkout.cache
    config = str(cache / "config")
    blobless = await _blobless(host, checkout)
    await host.reset(cache)
    if blobless:
        await _record_blobless(host, cache)
    off = hooks_off(cache)
    await host.git([*off, "init", "--quiet", "--bare", "--template=", str(cache)], cache.parent)
    settings = [("remote.origin.url", checkout.url), ("remote.origin.fetch", REFSPEC)]
    for key, value in [*settings, *(_PARTIAL if blobless else ())]:
        await host.git(["config", "--file", config, key, value], cache.parent)
    fetch = [*off, "fetch", "--quiet", "--prune", *(["--filter=blob:none"] if blobless else []), "origin"]
    for _ in range(FETCH_ATTEMPTS - 1):
        if await _ok(host.git, fetch, cache, network=True):
            return blobless
    await host.git(fetch, cache, network=True)
    return blobless


async def clone(git: Git, checkout: CachedCheckout, identity: tuple[str, str], *, blobless: bool) -> bool:
    """
    Clone the refreshed cache, sharing its objects, on the task branch; return whether the branch was pushed.

    The caller holds the cache's lock (`workspace_files.cache_lock`), as for `refresh`: a refresh deletes the config
    this clone reads.
    """
    repo, cache, path = checkout.repo, checkout.cache, checkout.worktree
    await git(["clone", "--quiet", "--shared", "--no-checkout", str(cache), str(path)], path.parent)
    await _ok(git, ["config", "--remove-section", "branch.master"], path)  # the empty clone's guess at a branch
    settings = [("remote.origin.url", checkout.url), ("remote.origin.fetch", REFSPEC)]
    for key, value in [*settings, *(_PARTIAL if blobless else ())]:  # blobless: each blob read comes from GitHub
        await git(["config", key, value], path)
    try:
        await git([*lfs_hooks(path), "lfs", "install", "--local", "--skip-smudge"], path)  # LFS files stay pointers
    except RunnerError as exc:
        msg = f"git LFS is missing where the workspace is prepared: install it from https://git-lfs.com ({exc})"
        raise RunnerError(msg) from exc
    copy = ["fetch", "--quiet", "--no-tags", str(cache), "+refs/remotes/origin/*:refs/remotes/origin/*"]
    await git(copy, path)  # local: the objects are the cache's already
    resumed = await _ok(git, ["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{repo.branch}"], path)
    start = f"origin/{repo.branch}" if resumed else f"origin/{repo.default_branch}"
    await git(["checkout", "--quiet", "--no-track", "-B", repo.branch, start], path, network=True)  # lazy blobs
    name, email = identity
    await git(["config", "user.name", name], path)
    await git(["config", "user.email", email], path)
    return resumed


@dataclass(frozen=True)
class HostCache:
    """The local runner's `CacheHost`: its git, and the cache's files on the host's disk."""

    git_command: Git

    async def git(self, args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:
        return await self.git_command(args, cwd, network=network)

    async def reset(self, cache: PurePath) -> None:
        await asyncio.to_thread(_reset_on_disk, Path(cache))


def _reset_on_disk(folder: Path) -> None:
    for name in RESET_FILES:
        (folder / name).unlink(missing_ok=True)
    hooks = folder / "hooks"
    if hooks.is_symlink() or hooks.is_file():
        hooks.unlink()
    elif hooks.exists():
        shutil.rmtree(hooks, onexc=make_writable_and_retry)
    hooks.mkdir(parents=True)


async def check_out(git: Git, checkout: CachedCheckout, identity: tuple[str, str]) -> bool:
    """Refresh the cache on the host, then clone it (the local runner's prepare); return whether the branch was pushed."""
    async with cache_lock(Path(checkout.cache)):  # the clone too: no refresh resets the cache while it reads it
        blobless = await refresh(HostCache(git), checkout)
        return await clone(git, checkout, identity, blobless=blobless)
