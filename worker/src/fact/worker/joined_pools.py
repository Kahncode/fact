"""
Serve the versions running here on a pool the runner joined since they started (`runner_config.keep_reading`).

A version starts its workers on every pool of its project served then (`version_workers.py`); each config round starts
the missing ones: a pool joined while other pools of its project were served, or one whose workers were lost. The
pool's secrets are checked and, for a `docker` one, the images of a version loaded without them are built. One that
fails is logged and tried again next round; the pool is held meanwhile (`serving_holds.py`).
"""

from fact.core.logging import get_logger
from fact.worker.load_errors import SECRET, WorkflowLoadError
from fact.worker.pool_switch import sandboxes_ready
from fact.worker.project_version import ProjectWorkflows
from fact.worker.secrets import check_secrets, runner_secrets
from fact.worker.version_workers import Machine, VersionWorkers

log = get_logger(__name__)


async def join_pools(workers: VersionWorkers) -> None:
    """Start the workers each version running here lacks on a pool of its project."""
    machine = workers.machine
    if machine is None:
        return
    for version, stacks in list(workers.on_pools.values()):
        for on_one in workers.pools_of(version):
            if stacks.running(on_one):
                continue
            pool = on_one.pool.name
            try:
                await _ready(on_one, machine)
                await stacks.start(on_one)
            except Exception:
                log.exception("pool_workers_not_started", project=version.project, version=version.version, pool=pool)
                continue
            log.info("pool_workers_started", project=version.project, version=version.version, pool=pool)


async def _ready(version: ProjectWorkflows, machine: Machine) -> None:
    """Refuse a version its pool cannot run: a secret missing (which the heartbeat names), an image that fails."""
    pool = version.pool.name
    try:
        check_secrets(version.project, version.workflows, runner_secrets(pool))
    except WorkflowLoadError as exc:
        if exc.cause == SECRET:
            machine.missing_secrets[pool] = sorted(exc.subject.split(","))
        raise
    machine.missing_secrets.pop(pool, None)
    if version.run_as.type == "docker":
        await sandboxes_ready(version, version.run_as, machine.images)
