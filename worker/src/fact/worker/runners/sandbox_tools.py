"""
The tools fact itself runs in a run's workspace, beside git: betterleaks, for the check before every push.

On `local`, the host's pinned binary (`fact.core.secrets.binary`, the one every scrub on write runs). On `docker`, the
pinned linux binary of `fact.core.betterleaks` for the host's architecture, never the project's image's: it lives in
a Docker volume of its own per version and platform (`fact-tools-betterleaks-<version>-<platform>`), which every run's
container mounts read-only at `TOOLS` (`docker_run_args.run_args`), so the agent can neither replace nor change it and an
image that ships none still has it. `ensure_volume` fills that volume before a container is made, once, holding the
volume's lock on the host (`workspace_files.cache_lock`, under `workspaces_dir`) so runs preparing at once never run a
binary another is still copying. A container of the run's image that never starts receives the binary through
`docker cp`, and a throwaway container checks it runs. fact starts it by its path; it reads the clone itself and starts
no git.
"""

import asyncio
import uuid
from pathlib import PurePosixPath

from fact.core import betterleaks, secrets
from fact.core.sandboxes import BETTERLEAKS_VOLUME_PREFIX, LABEL_TOOLS
from fact.core.settings import Settings
from fact.worker.runners import docker_cli
from fact.worker.runners.base import FactBetterleaks, RunnerError
from fact.worker.runners.workspace_files import cache_lock

TOOLS = docker_cli.TOOLS  # where the tools volume is mounted, read-only
BETTERLEAKS = TOOLS / "betterleaks"
_FILL = PurePosixPath("/fill")  # the volume in the container that fills it


def host_betterleaks() -> FactBetterleaks:
    """Return the host's pinned betterleaks, for a `local` runner; `BetterleaksError` when it is not installed."""
    return FactBetterleaks((str(secrets.binary()),))


def docker_betterleaks() -> FactBetterleaks:
    """Return the pinned linux betterleaks in the tools volume, for a `docker` runner's container."""
    return FactBetterleaks((str(BETTERLEAKS),))


def volume_name(platform: str) -> str:
    """Name the tools volume of this betterleaks version on `platform` (`linux_x64`, `linux_arm64`)."""
    return f"{BETTERLEAKS_VOLUME_PREFIX}{betterleaks.VERSION}-{platform.replace('_', '-')}"


async def _runs(volume: str, image: str) -> bool:
    """Whether the volume's betterleaks runs and is the pinned version, checked in a throwaway container."""
    readonly = f"type=volume,source={volume},target={TOOLS},readonly"
    args = ["run", "--rm", "--network", "none", "--mount", readonly, "--entrypoint", str(BETTERLEAKS), image, "version"]
    ran, lines = await docker_cli.runs(args)
    return ran and any(line.strip() == betterleaks.VERSION for line in lines)


async def ensure_volume(settings: Settings, image: str) -> str:
    """Return the tools volume, filled with the pinned linux betterleaks first if it is not there yet."""
    platform = betterleaks.linux_platform()
    volume = volume_name(platform)
    if await _runs(volume, image):
        return volume
    async with cache_lock(settings.workspaces_dir / volume):  # concurrent fills of one volume take turns
        if await _runs(volume, image):  # another run filled it while this one waited
            return volume
        return await _fill(settings, image, volume, platform)


async def _fill(settings: Settings, image: str, volume: str, platform: str) -> str:
    """Fill the tools volume with the pinned linux betterleaks and check it runs; the caller holds its lock."""
    try:  # on a linux host, the host's own (`secrets.binary`, which every scan runs)
        own = betterleaks.host_platform() == platform
        binary = secrets.binary() if own else await asyncio.to_thread(betterleaks.binary, platform, settings.data_dir)
    except betterleaks.BetterleaksError as exc:
        raise RunnerError(str(exc)) from exc
    await docker_cli.docker_ok(["volume", "create", "--label", f"{LABEL_TOOLS}=betterleaks", volume])
    filler = f"{volume}-fill-{uuid.uuid4().hex[:12]}"
    fill = ["container", "create", "--name", filler, "--mount", f"type=volume,source={volume},target={_FILL}"]
    await docker_cli.docker_ok([*fill, image, "true"])  # never started: it only receives the file
    try:
        await docker_cli.docker_ok(
            ["cp", str(binary), f"{filler}:{_FILL / BETTERLEAKS.name}"], docker_cli.REMOVE_TIMEOUT
        )
    finally:
        await docker_cli.docker(["rm", "--force", filler])
    if not await _runs(volume, image):
        msg = f"betterleaks {betterleaks.VERSION} does not run from the tools volume {volume} in the image {image}"
        raise RunnerError(msg)
    return volume
