"""
A dry run's clones on a `docker` pool (`fact.worker.runners.dry_clone`), made before its container starts.

The run's cache container (`docker_cache`: fact's own git, no agent session) mounts the run's volume at `/workspace`
beside the cache volume (`docker_run_args.cache_run_args`): it refreshes each repository's cache, then makes the run's
clone of it holding only the base SHA's history, and is removed. The run's own container then starts with its volume
alone: it never mounts the cache, whose later commits would be reachable there, and none of its commands gets a
GitHub token (`WorkspaceHandle.dry`). The refresh's fetch alone gets a read token, in the cache container.
"""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import LABEL_REPOS, repos_volume
from fact.core.types import WorkspaceSpec
from fact.worker.runners import docker_cli, docker_run_args
from fact.worker.runners.docker_cache import ContainerCache, TokenEnv, cached_checkout, lock
from fact.worker.runners.dry_clone import dry_clone
from fact.worker.runners.repo_cache import refresh


async def dry_clones(  # noqa: PLR0913, PLR0917 - the run's parts, then where its lock is
    spec: WorkspaceSpec,
    image: str,
    pool: RunnerPool,
    remote_url: Callable[[str], str],
    token_env: TokenEnv,
    identity: tuple[str, str],
    *,
    lock_dir: Path,
) -> dict[str, str]:
    """Refresh the cache and make each repository's dry clone in the run's volume; return the branches checked out."""
    full_names = [repo.full_name for repo in spec.repos]
    volume = repos_volume(pool.name, full_names)
    await docker_cli.docker_ok(["volume", "create", "--label", f"{LABEL_REPOS}=true", volume])
    checkouts = [replace(cached_checkout(spec, r, remote_url(r.full_name)), blobless=False) for r in spec.repos]
    container = docker_cli.cache_container(spec.run_id)
    workspace = docker_cli.volume_name(spec.run_id)
    async with lock(lock_dir, volume):
        await docker_cli.docker_ok(["rm", "--force", container])  # an earlier attempt's
        await docker_cli.docker_run(docker_run_args.cache_run_args(spec.run_id, image, pool, volume, workspace))
        try:
            host = ContainerCache(container, token_env)
            for checkout in checkouts:
                await refresh(host, checkout)
                await dry_clone(host.git, checkout, identity)  # no network: only the refresh gets a token
        finally:
            await docker_cli.docker_ok(["rm", "--force", container])
    return {repo.full_name: repo.branch for repo in spec.repos}
