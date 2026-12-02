"""
Sandbox images: built from a project version's home checkout when the worker loads it, never by a run.

A sandbox is `.fact/sandboxes/<name>/` (a Docker build context with its `Dockerfile`), named by a workflow class
(`FactWorkflow.sandbox`) or by the pool's `default_sandbox`. Its image is tagged `fact-sandbox/<project>/<name>:<hash>`,
the hash covering the folder's file paths and contents, and labeled as fact's (`fact.core.sandboxes`), so cleanup can
recognize it. fact's stock light image (`LIGHT_SANDBOX`, every light workspace's) is built from fact's own folder
(`fact.core.sandboxes.STOCK_SANDBOXES`) instead, tagged `fact-sandbox/fact-stock/light:<hash>`, and shared by every
project. A tag that already exists is not built again. A GitHub runners job, whose VM starts with no image, builds with
GitHub's cache (`cache="gha"`: buildx's `type=gha`, one scope per sandbox) instead of a registry. The name-to-tag map lives in the worker process: every load computes it again, so
losing it costs only the `docker image inspect` calls.
"""

from collections.abc import Iterable, Mapping
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.sandboxes import (
    LABEL_NAME,
    LABEL_PROJECT,
    LABEL_SANDBOX,
    LIGHT_SANDBOX,
    SANDBOXES_SUBDIR,
    STOCK_PROJECT,
    STOCK_SANDBOXES,
    image_tag,
)
from fact.worker.runners.base import ExecExit, ExecLine
from fact.worker.runners.process import build_env, spawn, stream

log = get_logger(__name__)

DOCKER = "docker"  # the CLI, found on PATH
INFO_TIMEOUT_S = 60.0
INSPECT_TIMEOUT_S = 60.0
BUILD_TIMEOUT_S = 3600.0
TAIL_LINES = 20  # of a failed build's output, in its error
GHA_CACHE = "gha"  # GitHub Actions' cache: needs a buildx builder and the job's `ACTIONS_*` cache variables


def cache_args(cache: str | None, scope: str) -> list[str]:
    """Return the build's cache arguments: GitHub's cache, read and written in `scope`, and the image loaded."""
    if cache is None:
        return []
    if cache != GHA_CACHE:
        msg = f"unknown sandbox build cache {cache!r}"
        raise ValueError(msg)
    return ["--cache-from", f"type=gha,scope={scope}", "--cache-to", f"type=gha,mode=max,scope={scope}", "--load"]


class SandboxError(RuntimeError):
    """A sandbox folder is missing or its image failed to build; the message names the project and the sandbox."""

    def __init__(self, message: str, sandbox: str) -> None:
        super().__init__(message)
        self.sandbox = sandbox


class DockerUnavailableError(RuntimeError):
    """`docker info` fails: a runner cannot serve the `docker` pool until it answers (it holds its slots meanwhile)."""


async def _docker(args: list[str], cwd: Path, timeout: float) -> tuple[int, list[str]]:  # noqa: ASYNC109
    """Run `docker <args>`; return its exit code and merged output lines. A missing CLI exits 127."""
    try:
        proc = await spawn([DOCKER, *args], cwd, build_env(None))
    except FileNotFoundError:
        return 127, [f"{DOCKER}: command not found"]
    lines: list[str] = []
    code = -1
    async for out in stream(proc, timeout):
        if isinstance(out, ExecLine):
            lines.append(out.text)
        elif isinstance(out, ExecExit):
            code = out.exit_code
    return code, lines


async def check_docker(cwd: Path) -> None:
    """Raise `DockerUnavailableError` unless `docker info` succeeds."""
    code, lines = await _docker(["info", "--format", "{{.ServerVersion}}"], cwd, INFO_TIMEOUT_S)
    if code != 0:
        detail = " ".join(lines[-TAIL_LINES:]).strip()
        msg = (
            f"Docker is not available (`docker info` exited {code}: {detail}); a project uses the docker runner pool, "
            "so start Docker on this machine (Docker Desktop on Windows and macOS): the runner holds its docker pool's "
            "slots until `docker info` answers, and tries it again each config round"
        )
        raise DockerUnavailableError(msg)


async def _build(project: str, name: str, folder: Path, tag: str, cache: str | None) -> None:
    labels = [f"{LABEL_SANDBOX}=true", f"{LABEL_PROJECT}={project}", f"{LABEL_NAME}={name}"]
    args = ["build", "--progress=plain", "--tag", tag, *cache_args(cache, f"fact-sandbox-{project}-{name}")]
    for label in labels:
        args += ["--label", label]
    log.info("sandbox_build_started", project=project, sandbox=name, tag=tag)
    proc = await spawn([DOCKER, *args, str(folder)], folder, build_env(None))
    tail: list[str] = []
    code = -1
    async for out in stream(proc, BUILD_TIMEOUT_S):
        if isinstance(out, ExecLine):
            log.info("sandbox_build_output", project=project, sandbox=name, line=out.text)
            tail = [*tail[-(TAIL_LINES - 1) :], out.text]
        elif isinstance(out, ExecExit):
            code = out.exit_code
    if code != 0:
        msg = f"project {project}: sandbox {name!r} failed to build (exit {code}): " + "\n".join(tail)
        raise SandboxError(msg, name)
    log.info("sandbox_built", project=project, sandbox=name, tag=tag)


def _folder(checkout: Path, name: str) -> Path:
    """Return sandbox `name`'s build context: fact's own for the stock light image, else the project's."""
    return STOCK_SANDBOXES / name if name == LIGHT_SANDBOX else checkout / SANDBOXES_SUBDIR / name


async def build_sandboxes(
    project: str, checkout: Path, names: Iterable[str], cache: str | None = None
) -> Mapping[str, str]:
    """
    Build each named sandbox of `checkout` whose tag does not exist yet; return each name's tag.

    `cache`: `GHA_CACHE` to build with GitHub's cache (a GitHub runners job), else Docker's local one.

    Raise `DockerUnavailableError` when `docker info` fails, and `SandboxError` for a missing folder or failed build.
    """
    folders = {name: _folder(checkout, name) for name in sorted(set(names))}
    for name, folder in folders.items():
        if not folder.is_dir():
            msg = f"project {project}: sandbox {name!r} has no folder {SANDBOXES_SUBDIR.as_posix()}/{name}/"
            raise SandboxError(msg, name)
    if not folders:
        return {}
    await check_docker(checkout)
    tags: dict[str, str] = {}
    for name, folder in folders.items():
        owner = STOCK_PROJECT if name == LIGHT_SANDBOX else project
        tag = image_tag(owner, name, folder)
        code, _ = await _docker(["image", "inspect", "--format", "{{.Id}}", tag], checkout, INSPECT_TIMEOUT_S)
        if code == 0:
            log.info("sandbox_reused", project=owner, sandbox=name, tag=tag)
        else:
            await _build(owner, name, folder, tag, cache)
        tags[name] = tag
    return tags
