"""A runner prunes Docker's build cache after it built images, where the daemon is fact's alone (`fact.core.docker_build_cache`)."""

from collections.abc import Sequence
from pathlib import Path

from fact.core.docker_build_cache import INFO, PRUNE_HELP, freed, may_prune, prune_commands
from fact.core.logging import get_logger
from fact.worker import sandboxes

log = get_logger(__name__)

PRUNE_TIMEOUT_S = 300.0  # one cut short is finished by a later one


async def _docker(args: Sequence[str], cwd: Path) -> list[str]:
    code, lines = await sandboxes.docker(list(args), cwd, PRUNE_TIMEOUT_S)
    if code != 0:
        msg = f"docker {' '.join(args[:2])} exited {code}: {' '.join(lines[-sandboxes.TAIL_LINES :])}"
        raise RuntimeError(msg)
    return lines


async def prune_build_cache(cwd: Path) -> None:
    """Prune on rootless Docker, logging what each prune freed; a failure is logged and never fails the build."""
    try:
        info = await _docker(INFO, cwd)
        if not may_prune(next((line for line in info if line.startswith("{")), "")):  # beside any warning on stderr
            return
        for command in prune_commands("\n".join(await _docker(PRUNE_HELP, cwd))):
            if space := freed("\n".join(await _docker(command, cwd))):
                log.info("build_cache_pruned", limit=" ".join(command[3:]), freed=space)
    except Exception as exc:  # noqa: BLE001 - the images are built: the next build or cleanup pass prunes
        log.warning("build_cache_prune_failed", error=str(exc))
