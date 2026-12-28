"""
fact's own refresh of a `docker` pool's repository cache, in a short-lived container no agent session ever runs in.

A run's sandbox mounts the cache volume read-only (`docker_run_args.run_args`), so only this step writes it: before the
run's container starts, the cache container (`fact-run-<run_id>-cache`, the run's image and hardening, the pool's
`run_args`, the cache volume writable at `/repos` and nothing else) runs `repo_cache.refresh` for each repository,
then is removed, holding the volume's lock on the host (`lock`) so refreshes of one volume take turns; the runner
holds it again while it clones the cache in the run's sandbox (`repo_cache.clone`), so no refresh resets it then. The
fetch alone gets the run's read token, as `GITHUB_TOKEN` in its own `docker exec` and read by a credential helper
passed with `-c` to that one command; the container's git config holds nothing.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath

from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import LABEL_REPOS, repos_volume
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import docker_cli, docker_exec, docker_run_args
from fact.worker.runners.base import ExecLine, RunnerError
from fact.worker.runners.docker_exec import ExecOptions
from fact.worker.runners.repo_cache import CachedCheckout, cache_name
from fact.worker.runners.repo_cache import refresh as refresh_cache
from fact.worker.runners.workspace_files import cache_lock, folder
from filelock import AsyncFileLock

TIMEOUT = 600.0
TOKEN_ENV = "GITHUB_TOKEN"  # noqa: S105 - the variable's name, not a token
CREDENTIAL_HELPER = f'!f() {{ test "$1" = get && echo username=x-access-token && echo "password=${TOKEN_ENV}"; }}; f'
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}
# `repo_cache.RESET_FILES`, then `hooks/` emptied
_RESET = (
    'rm -f "$0/config" "$0/objects/info/alternates" "$0/objects/info/http-alternates"'
    ' && rm -rf "$0/hooks" && mkdir -p "$0/hooks"'
)

TokenEnv = Callable[[], Awaitable[dict[str, str]]]


async def run(  # noqa: PLR0913 - the command, where it runs, then how its failure reads
    container: str,
    argv: Sequence[str],
    cwd: PurePosixPath,
    env: Mapping[str, str],
    *,
    answers: Sequence[int] = (),
    name: Sequence[str] | None = None,
) -> str:
    """
    Run a command of fact's own in `container`; its output, or `RunnerError` with it unless it exits 0.

    `answers` are the other exit codes allowed when it printed nothing. The error names the words of `name`, else the
    first two of `argv`.
    """
    lines: list[str] = []
    code = -1
    async for item in docker_exec.exec_stream(container, argv, cwd, env, ExecOptions(TIMEOUT)):
        if isinstance(item, ExecLine):
            lines.append(item.text)
        else:
            code = item.exit_code
    out = "\n".join(lines)
    if code != 0 and (code not in answers or out.strip()):
        msg = f"{' '.join(argv[:2] if name is None else name)} failed ({code}) in {container}: {out}"
        raise RunnerError(msg)
    return out


@dataclass(frozen=True)
class ContainerCache:
    """The `CacheHost` of the cache container: git and the reset run there, the token for a network command only."""

    container: str
    token_env: TokenEnv

    async def git(
        self, args: Sequence[str], cwd: PurePath, *, network: bool = False, answers: Sequence[int] = ()
    ) -> str:
        helper = ["-c", "credential.helper=", "-c", f"credential.https://github.com.helper={CREDENTIAL_HELPER}"]
        env = {**_GIT_ENV, **(await self.token_env() if network else {})}
        argv = ["git", *(helper if network else []), *args]
        cwd, name = PurePosixPath(cwd), ["git", *args]
        return (await run(self.container, argv, cwd, env, answers=answers, name=name)).strip()

    async def reset(self, cache: PurePath) -> None:
        await run(self.container, ["sh", "-c", _RESET, str(cache)], docker_cli.REPOS, {})


def lock(lock_dir: Path, volume: str) -> AsyncFileLock:
    """Return the cache volume's lock under `lock_dir`, held by each refresh of it and each clone of it (`repo_cache`)."""
    return cache_lock(lock_dir / volume)


def cached_checkout(repo: RepoCheckout, url: str, root: PurePosixPath = docker_cli.WORKSPACE) -> CachedCheckout:
    """Return a light workspace's repository: its cache under `/repos` and the run's clone under `root`."""
    cache, clone = docker_cli.REPOS / cache_name(repo.full_name), root / folder(repo.full_name)
    return CachedCheckout(repo, cache, clone, url)


async def refresh(  # noqa: PLR0913 - the run's parts, then where its lock is
    spec: WorkspaceSpec,
    image: str,
    pool: RunnerPool,
    remote_url: Callable[[str], str],
    token_env: TokenEnv,
    *,
    lock_dir: Path,
) -> str:
    """
    Create (or find) the cache volume of exactly the run's repositories (`repos_volume`) and refresh it.

    Each repository's cache is refreshed in the run's cache container, removed after; return the volume. Refreshes of one volume take turns on its lock under `lock_dir`
    (`lock`): a refresh deletes the config it, a concurrent one and a clone read.
    """
    full_names = [repo.full_name for repo in spec.repos]
    volume = repos_volume(pool.name, full_names)
    await docker_cli.docker_ok(["volume", "create", "--label", f"{LABEL_REPOS}=true", volume])
    checkouts = [cached_checkout(repo, remote_url(repo.full_name)) for repo in spec.repos]
    container = docker_cli.cache_container(spec.run_id)
    async with lock(lock_dir, volume):
        await docker_cli.docker_ok(["rm", "--force", container])  # an earlier attempt's
        await docker_cli.docker_run(docker_run_args.cache_run_args(spec.run_id, image, pool, volume))
        try:
            host = ContainerCache(container, token_env)
            for checkout in checkouts:
                await refresh_cache(host, checkout)
        finally:
            await docker_cli.docker_ok(["rm", "--force", container])
    return volume
