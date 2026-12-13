"""
A dry run's clone (`docs/spec/21-experiments-and-benchmarks.md`, Dry runs; `fact.core.dry_run`).

Each repository of a dry run is a new repository holding only what its base SHA reaches, fetched from the runner's
repository cache (`repo_cache`) by that SHA alone: `git init`, then `git fetch <cache> <sha>`, which copies the objects
(no `--shared`, no alternates: the cache is never borrowed from), writes no `FETCH_HEAD` and adds no remote. So nothing
newer than the base is reachable with git, and the clone has no remote to fetch it from.

Its refs: the task branch checked out at the base, and `refs/remotes/origin/<default branch>` at the base too, the
base every step compares the run's change against (what it is ahead of, what changed since), with no `origin` remote
behind it. LFS files stay pointers, as in a light workspace (no remote to download them from).
"""

from fact.core.types import RepoCheckout
from fact.worker.runners.base import RunnerError, lfs_hooks
from fact.worker.runners.repo_cache import CachedCheckout, Git, hooks_off


def base_of(repo: RepoCheckout) -> str:
    """Return the repository's base SHA; `RunnerError` when the run names none (a dry run starts at one)."""
    if not repo.base_sha:
        msg = f"a dry run names no base SHA for {repo.full_name}"
        raise RunnerError(msg)
    return repo.base_sha


async def dry_clone(git: Git, checkout: CachedCheckout, identity: tuple[str, str]) -> None:
    """
    Make the run's clone of the cache holding only the base SHA's history, on the task branch at the base.

    The caller holds the cache's lock (`workspace_files.cache_lock`), as a light clone's does. A base the cache lacks
    fails (`RunnerError`): the cache is refreshed first, so the SHA is not one of the repository's.
    """
    repo, cache, path = checkout.repo, checkout.cache, checkout.worktree
    sha = base_of(repo)
    await git(["init", "--quiet", "--template=", str(path)], path.parent)
    fetch = [*hooks_off(cache), "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", str(cache), sha]
    try:
        await git(fetch, path)
    except RunnerError as exc:
        msg = f"the repository cache of {repo.full_name} has no commit {sha}: {exc}"
        raise RunnerError(msg) from exc
    await git(["update-ref", f"refs/remotes/origin/{repo.default_branch}", sha], path)
    try:
        await git([*lfs_hooks(path), "lfs", "install", "--local", "--skip-smudge"], path)  # LFS files stay pointers
    except RunnerError as exc:
        msg = f"git LFS is missing where the workspace is prepared: install it from https://git-lfs.com ({exc})"
        raise RunnerError(msg) from exc
    await git(["checkout", "--quiet", "--no-track", "-B", repo.branch, sha], path)
    name, email = identity
    await git(["config", "user.name", name], path)
    await git(["config", "user.email", email], path)
