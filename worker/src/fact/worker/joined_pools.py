"""
Serve the versions running here on a pool the runner joined since they started (`runner_config.keep_reading`).

A version starts its workers on every pool of its project served then (`version_workers.py`); each config round starts
the missing ones: a pool joined while other pools of its project were served, or one whose workers were lost. The
images of a version loaded without them are built for a `docker` one. One that fails is logged and tried again next
round; the pool is held meanwhile (`serving_holds.py`).
"""

from fact.core.logging import get_logger
from fact.worker.pool_switch import sandboxes_ready
from fact.worker.version_workers import VersionWorkers

log = get_logger(__name__)


async def join_pools(workers: VersionWorkers) -> None:
    """Start the workers each version running here lacks on a pool of its project."""
    machine = workers.machine
    for version, stacks in list(workers.on_pools.values()):
        for on_one in workers.pools_of(version):
            if stacks.running(on_one):
                continue
            pool = on_one.pool.name
            try:
                if on_one.run_as.type == "docker":
                    await sandboxes_ready(on_one, on_one.run_as, machine.images)
                await stacks.start(on_one)
            except Exception as exc:
                stacks.failed(on_one, exc)
                log.exception("pool_workers_not_started", project=version.project, version=version.version, pool=pool)
                continue
            log.info("pool_workers_started", project=version.project, version=version.version, pool=pool)
