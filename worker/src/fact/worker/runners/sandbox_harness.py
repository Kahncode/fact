"""
`fact-harness` on a `docker` runner: installed once per runner and factory SHA, ahead of the first turn, never per run.

fact's SDK commands (`fact-check`: `fact.core.fact_check.FACT_TOOLS`) are installed beside it, in the
same volume, so the factory's sessions check a `.fact/` with the worker's own fact version (`fact.worker.fact_tools`).

The light container (and every run's) is made fresh per run, so `uvx` there would resolve and build `fact-harness`
from git, and download its Python and dependencies, before every new run's first turn and every Resume planning. It
lives instead in a Docker volume of its own per factory SHA (`fact-tools-harness-<sha>`, `fact.core.sandboxes`),
which every run's container mounts read-only at `HARNESS` (`docker_run_args.run_args`), so the agent can change nothing a
later run executes; fact starts it by its path (`fact.core.fact_harness.harness_command`'s `executable`).

The volume holds a uv tool environment and the Python it runs on (uv's managed CPython, installed into the volume
too), so it starts in any image of the runner without the network and without the image's own Python. `ensure_volume`
fills it before a container is made, once, holding the volume's lock on the host (`workspace_files.cache_lock`, as
`sandbox_tools` fills betterleaks'): a container of the run's image, which has uv as `uvx` needed before, runs
`uv tool install` into the volume, once for `fact-harness` and once for `fact-sdk`, then a throwaway container with no
network checks both start from it.

A fill that fails (no network, a factory SHA not pushed to GitHub, an image without uv) is logged and the container
is made without the volume: the agent step then runs `uvx` as before (`DockerRunner.fact_harness`), so it is never
worse than that. The failure is remembered for the worker's life (`_FAILED`, per volume and image), so later prepares
and every Resume planning make their container at once instead of trying the same fill again under the lock; a worker
restart tries it once more. fact's own repository runs its clone's harness (`uv run --project`), whatever is mounted.
"""

from fact.core.fact_check import PYTHON, sdk_source
from fact.core.fact_harness import harness_source
from fact.core.factory_sha import UNKNOWN
from fact.core.logging import get_logger
from fact.core.pins import SHA
from fact.core.sandboxes import LABEL_TOOLS, harness_volume
from fact.core.settings import Settings
from fact.worker.runners import docker_cli
from fact.worker.runners.base import RunnerError
from fact.worker.runners.workspace_files import cache_lock

log = get_logger(__name__)

HARNESS = docker_cli.HARNESS  # where the harness volume is mounted, read-only
BIN = HARNESS / "bin"
EXECUTABLE = BIN / "fact-harness"
CHECK = BIN / "fact-check"  # fact-sdk's, installed beside the harness; its start is checked with it
FILL_TIMEOUT = 900.0  # a first install downloads Python and the harness's dependencies
_FOLDERS = ("bin", "python", "tools")  # what a fill writes in the volume, removed first by the next one
# where `uv tool install` puts everything: the volume, mounted where the runs mount it (the scripts' shebangs and the
# environment's Python link are absolute paths); its cache in the throwaway container
_UV_ENV = {
    "UV_TOOL_DIR": str(HARNESS / "tools"),
    "UV_TOOL_BIN_DIR": str(HARNESS / "bin"),
    "UV_PYTHON_INSTALL_DIR": str(HARNESS / "python"),
    "UV_PYTHON_PREFERENCE": "only-managed",
    "UV_CACHE_DIR": "/tmp/fact-harness-uv-cache",  # noqa: S108 - the throwaway container's own /tmp
    "UV_LINK_MODE": "copy",
    "UV_NO_CONFIG": "1",
}
_FAILED: set[tuple[str, str]] = set()  # (volume, image) whose fill failed in this worker: not tried again


def installs(sha: str) -> bool:
    """Whether `sha` names a commit a volume can be filled from (a source tree's `unknown` cannot)."""
    return sha != UNKNOWN and SHA.match(sha) is not None


def _mount(volume: str, *, readonly: bool) -> str:
    return f"type=volume,source={volume},target={HARNESS}" + (",readonly" if readonly else "")


async def _runs(volume: str, image: str) -> bool:
    """
    Whether the volume's `fact-harness` (it imports every adapter) and `fact-check` start with no network.

    In a throwaway container. A volume holding only the harness is filled again.
    """
    mount = _mount(volume, readonly=True)
    starts = '"$0" --help >/dev/null && "$1" --help >/dev/null'
    entry = ["--entrypoint", docker_cli.SH, image, "-c", starts, str(EXECUTABLE), str(CHECK)]
    args = ["run", "--rm", "--network", "none", "--mount", mount, *entry]
    ran, _ = await docker_cli.runs(args)
    return ran


async def ensure_volume(settings: Settings, image: str, sha: str) -> str | None:
    """Return the harness volume of `sha`, filled first if it is not there yet; None when it cannot be."""
    volume = harness_volume(sha)
    if not installs(sha) or (volume, image) in _FAILED:  # a fill failed already: uvx, no new try per container
        return None
    if await _runs(volume, image):
        return volume
    async with cache_lock(settings.workspaces_dir / volume):  # concurrent fills of one volume take turns
        if await _runs(volume, image):  # another run filled it while this one waited
            return volume
        if (volume, image) in _FAILED:  # another run's fill failed while this one waited
            return None
        try:
            return await _fill(image, volume, sha)
        except RunnerError as exc:
            log.warning("harness_volume_not_filled", volume=volume, image=image, error=str(exc))
            _FAILED.add((volume, image))
            return None


async def _fill(image: str, volume: str, sha: str) -> str:
    """Install `fact-harness` and `fact-sdk` at `sha` in the volume and check they start; the caller holds its lock."""
    await docker_cli.docker_ok(["volume", "create", "--label", f"{LABEL_TOOLS}=harness", volume])
    writable = _mount(volume, readonly=False)
    # a new volume's folder is root's: the runs' user gets it, emptied of what a fill that stopped halfway left
    clear = f'cd "$0" && rm -rf {" ".join(_FOLDERS)} && chown {docker_cli.USER} .'
    root = ["run", "--rm", "--network", "none", "--user", "root", "--mount", writable, "--entrypoint", docker_cli.SH]
    await docker_cli.docker_ok([*root, image, "-c", clear, str(HARNESS)], docker_cli.REMOVE_TIMEOUT)
    env = [flag for name, value in sorted(_UV_ENV.items()) for flag in ("--env", f"{name}={value}")]
    install = ["run", "--rm", "--user", docker_cli.USER, "--mount", writable, *env, "--entrypoint", "uv", image]
    for source in (harness_source(sha), sdk_source(sha)):
        tool = ["tool", "install", "--compile-bytecode", "--python", PYTHON, source]
        await docker_cli.docker_ok([*install, *tool], FILL_TIMEOUT)
    if not await _runs(volume, image):
        msg = f"fact-harness or fact-check at {sha} does not start from the volume {volume} in the image {image}"
        raise RunnerError(msg)
    log.info("harness_volume_filled", volume=volume, image=image)
    return volume


async def mounted(container: str, sha: str) -> bool:
    """Whether the run's container mounts the harness volume of `sha` read-only (so the agent step may run it)."""
    if not installs(sha):
        return False
    fmt = "{{range .Mounts}}{{.Name}}\t{{.Destination}}\t{{.RW}}\n{{end}}"
    code, lines = await docker_cli.docker(["container", "inspect", "--format", fmt, container])
    return code == 0 and f"{harness_volume(sha)}\t{HARNESS}\tfalse" in (line.strip() for line in lines)
