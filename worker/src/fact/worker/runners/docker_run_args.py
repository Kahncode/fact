"""The `docker run` arguments of the containers fact starts: a run's own, a pool's shared light one, a cache's."""

from collections.abc import Sequence

from fact.core.light_sandbox import LABEL_LIGHT
from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import LABEL_RUN, container_name, volume_name
from fact.worker.runners.base import RunnerError
from fact.worker.runners.docker_cli import HARNESS, REPOS, TOOLS, USER, WORKSPACE, cache_container


def _hardening(pool: RunnerPool) -> list[str]:
    return [
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", pool.memory,
        "--cpus", str(pool.cpus),
        "--pids-limit", str(pool.pids),
    ]  # fmt: skip


def run_args(  # noqa: PLR0913 - the run, its image and its pool's and workflow's arguments, and its volumes
    run_id: str,
    image: str,
    pool: RunnerPool,
    sandbox_args: Sequence[str],
    repos_volume: str | None = None,
    *,
    tools_volume: str | None = None,
    harness_volume: str | None = None,
    login_mounts: Sequence[str] = (),
) -> list[str]:
    """
    `docker run` arguments: fact's hardening, then the pool's `run_args`, then the workflow's, so the most specific wins.

    `RunnerError` when the pool refuses one of the workflow's arguments (`RunnerPool.refused_sandbox_args`): the version
    was refused when it loaded, and this checks again just before the container starts.

    The only mounts are the run's named volume, the tools volume read-only (`sandbox_tools`: the push check's
    betterleaks), the harness volume read-only (`sandbox_harness`: `fact-harness` at the factory SHA, which a later run
    executes too), for a light workspace its repository cache volume at `/repos`, read-only (`repo_cache`), and the
    folder of each harness login that signs the pool's sessions in (`login_mounts`, `docker_logins`), the one bind
    mount. No Docker socket.
    """
    _check_sandbox_args(pool, sandbox_args)
    own = _own(container_name(run_id), f"{LABEL_RUN}={run_id}", volume_name(run_id))
    own += [*_read_only(tools_volume, harness_volume, repos_volume), *login_mounts]
    return ["run", "--detach", *_hardening(pool), *own, *pool.run_args, *sandbox_args, image, "sleep", "infinity"]


def light_run_args(  # noqa: PLR0913 - the container, its image and its pool's and workflow's arguments, and its volumes
    name: str,
    image: str,
    pool: RunnerPool,
    sandbox_args: Sequence[str],
    repos_volume: str,
    *,
    tools_volume: str | None = None,
    harness_volume: str | None = None,
    login_mounts: Sequence[str] = (),
) -> list[str]:
    """
    `docker run` arguments of a pool's shared light container (`fact.core.light_sandbox`): as a run's, but its own.

    Labeled with the pool's key instead of a run, its volume (named as it) at `/workspace` holding one folder per
    session; the same mounts as a light run's container, and the same check of the workflow's arguments.
    """
    _check_sandbox_args(pool, sandbox_args)
    own = _own(name, f"{LABEL_LIGHT}={pool.name}", name)
    own += [*_read_only(tools_volume, harness_volume, repos_volume), *login_mounts]
    return ["run", "--detach", *_hardening(pool), *own, *pool.run_args, *sandbox_args, image, "sleep", "infinity"]


def _check_sandbox_args(pool: RunnerPool, sandbox_args: Sequence[str]) -> None:
    if refused := pool.refused_sandbox_args(sandbox_args):
        msg = f"runner pool {pool.name} refuses the workflow's sandbox_args: {', '.join(map(str, refused))}"
        raise RunnerError(msg)


def _own(name: str, label: str, volume: str) -> list[str]:
    return [
        "--name", name,
        "--init",
        "--user", USER,
        "--label", label,
        "--mount", f"type=volume,source={volume},target={WORKSPACE}",
        "--workdir", str(WORKSPACE),
    ]  # fmt: skip


def _read_only(tools_volume: str | None, harness_volume: str | None, repos_volume: str | None) -> list[str]:
    own: list[str] = []
    if tools_volume is not None:
        own += ["--mount", f"type=volume,source={tools_volume},target={TOOLS},readonly"]
    if harness_volume is not None:
        own += ["--mount", f"type=volume,source={harness_volume},target={HARNESS},readonly"]
    if repos_volume is not None:
        own += ["--mount", f"type=volume,source={repos_volume},target={REPOS},readonly"]
    return own


def cache_run_args(
    run_id: str, image: str, pool: RunnerPool, repos_volume: str, workspace_volume: str | None = None
) -> list[str]:
    """
    `docker run` arguments of the cache container: the run's hardening and the pool's `run_args`, the cache writable.

    It mounts nothing else and takes none of the workflow's `sandbox_args`; it runs only fact's own git commands. A
    dry run's (`workspace_volume`) mounts the run's volume at `/workspace` too, where it makes the run's clones
    (`docker_dry`), so the run's own container never mounts the cache.
    """
    own = [
        "--name", cache_container(run_id),
        "--init",
        "--user", USER,
        "--label", f"{LABEL_RUN}={run_id}",
        "--mount", f"type=volume,source={repos_volume},target={REPOS}",
        "--workdir", str(REPOS),
    ]  # fmt: skip
    if workspace_volume is not None:
        own += ["--mount", f"type=volume,source={workspace_volume},target={WORKSPACE}"]
    return ["run", "--detach", *_hardening(pool), *own, *pool.run_args, image, "sleep", "infinity"]
