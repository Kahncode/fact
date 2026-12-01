"""
The runner's repository cache: a light workspace's repositories are worktrees of it, after a fetch, never fresh clones.

A light workspace (`WorkspaceSpec.light`: planning, onboarding) is prepared while a person waits, so its cost is a
fetch and a local clone (`docs/spec/16-decisions.md`, Interactive sessions resume fast). The cache holds one bare
repository per GitHub repository, `<owner>.<repo>.git` (on the local runner under `<data_dir>/repos/cache/`; on
`docker` in a volume mounted at `/repos` in each light container, one volume per set of repositories, so a run sees
only the repositories it may read). Each prepare:

1. makes the bare repository the first time (`git init --bare`, `origin` the GitHub URL, LFS smudging skipped, and
   blobless with `blobless`, as onboarding's shallow clone was);
2. fetches `origin` (retried a few times: another run fetching the same cache holds its ref locks for a moment);
3. clones the cache into the run's folder with `--shared` (its objects borrowed through `objects/info/alternates`, so
   nothing is copied), points the clone's `origin` at GitHub, copies the cache's `origin/*` refs into it, checks out
   the task branch from `origin/<branch>` when pushed, else from the default branch, and sets the commit identity.

The run's clone is its own repository: its commits, index and HEAD are in its own `.git`, and it registers nothing in
the cache. Runs of one project on `docker` share the cache volume and the same path, `/workspace/<repo>`, in their own
containers, so a worktree registered in the cache under that path would be pruned or taken over by the next run's
prepare (#318). A blobless clone fetches the blobs its checkout reads from GitHub into its own objects. The cache only
grows through fetches, and git prunes an unreachable object only after two weeks, far longer than a light workspace
lives. Every command goes through `git`, the runner's own, which runs it on the host or in the container and fails
with `RunnerError`.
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


async def _ensure(git: Git, checkout: CachedCheckout) -> None:
    """Make the bare repository unless it is there with this `origin`; idempotent, so two runs may race on it."""
    cache = checkout.cache
    if await _ok(git, ["--git-dir", str(cache), "config", "--get", "remote.origin.url"], cache.parent):
        return
    await git(["init", "--quiet", "--bare", str(cache)], cache.parent)
    settings = [
        ("remote.origin.url", checkout.url),
        ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
    ]
    if checkout.blobless:  # a partial clone: each blob fetched the first time a worktree reads it
        settings += [("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none")]
    for key, value in settings:
        await git(["config", key, value], cache)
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
    """Fetch into the cache and clone it, sharing its objects, on the task branch; return whether it was pushed."""
    repo, cache, clone = checkout.repo, checkout.cache, checkout.worktree
    await _ensure(git, checkout)
    await _fetch(git, checkout)
    await git(["clone", "--quiet", "--shared", "--no-checkout", str(cache), str(clone)], clone.parent)
    await _ok(git, ["config", "--remove-section", "branch.master"], clone)  # the empty clone's guess at a branch
    settings = [("remote.origin.url", checkout.url), ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")]
    partial = await _ok(git, ["config", "--get", "remote.origin.partialclonefilter"], cache)  # the first run's choice
    if partial:  # the clone fetches each blob it reads from GitHub, into its own objects
        settings += [("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none")]
    for key, value in settings:
        await git(["config", key, value], clone)
    await git(["lfs", "install", "--local", "--skip-smudge"], clone)  # LFS files stay pointers, as in the cache
    copy = ["fetch", "--quiet", "--no-tags", str(cache), "+refs/remotes/origin/*:refs/remotes/origin/*"]
    await git(copy, clone)  # local: the objects are the cache's already
    resumed = await _ok(git, ["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{repo.branch}"], clone)
    start = f"origin/{repo.branch}" if resumed else f"origin/{repo.default_branch}"
    await git(["checkout", "--quiet", "--no-track", "-B", repo.branch, start], clone, network=True)  # lazy blobs
    name, email = identity
    await git(["config", "user.name", name], clone)
    await git(["config", "user.email", email], clone)
    return resumed
