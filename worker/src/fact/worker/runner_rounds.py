"""
A runner's config rounds (`config_versions.py`), each first checking its machine.

Each round checks Docker, switches its pools' types, serves the versions running here on the pools joined since
(`joined_pools.py`) and the built-in workflows of its projects (`builtin_versions.py`), then looks for each project's new version.
"""

from typing import cast

from fact.worker.bases import Bases
from fact.worker.builtin_versions import BuiltinVersions
from fact.worker.config_versions import ConfigVersions
from fact.worker.docker_watch import DockerWatch
from fact.worker.generation import Served, still_newest
from fact.worker.joined_pools import join_pools
from fact.worker.pool_switch import switch_pools
from fact.worker.process import version_ops
from fact.worker.registry import ApiRegistry
from fact.worker.runner_pools import RunnerPools
from fact.worker.version_workers import Machine, VersionWorkers


def config_rounds(  # noqa: PLR0913 - what its rounds act on
    workers: VersionWorkers,
    served: Served,
    registry: ApiRegistry,
    bases: Bases,
    factory: str,
    *,
    parts: tuple[RunnerPools, DockerWatch, BuiltinVersions],
) -> ConfigVersions:
    """Return the runner's config rounds: each first checks Docker, switches pools and serves the built-in workflows."""
    (pools, docker_watch, builtins), settings = parts, workers.settings
    machine_ = cast("Machine", workers.machine)

    async def before_round() -> None:
        await docker_watch.check()
        served_now = [*versions.current.values(), *versions.draining.values(), *builtins.on_pools.values()]
        await switch_pools(pools, served_now, machine_.images)
        await join_pools(workers)
        await builtins.sync()

    ops = version_ops(
        workers,
        served,
        factory,
        registry,
        before_round=before_round,
        settings_now=lambda: pools.settings,
        bases=bases,
        pushes=lambda: registry.pushes,
    )
    versions = ConfigVersions(builtins.watching(ops), watch=lambda: still_newest(settings, served))
    return versions
