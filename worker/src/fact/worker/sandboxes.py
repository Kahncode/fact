"""
Sandbox images in Docker: what one image is built from (`SandboxBuild`), and the `docker` calls that build and inspect it.

A sandbox is `.fact/sandboxes/<name>/` (a Docker build context with its `Dockerfile`) in a project version's home
checkout; fact's stock image (`STOCK_SANDBOX`) is built from fact's own folder (`fact.core.sandboxes.STOCK_FOLDER`)
instead, tagged `fact-sandbox/fact-stock/stock:<hash>` and shared by every project. A project image whose Dockerfile
declares `ARG FACT_STOCK_IMAGE` is given the stock image's tag there (`--build-arg`), so the stock image is built
first (`sandbox_builds.build_sandboxes`). Each image is labeled as fact's (`fact.core.sandboxes`), so cleanup can
recognize it.

A GitHub runners job, whose VM starts with no image, builds with GitHub's cache (`cache="gha"`: buildx's `type=gha`,
one scope per sandbox) instead of a registry. Its buildx builder (a container of its own) does not see the images of
the VM's Docker, so a project image built on the stock image is built there with `docker buildx bake`, the stock
image a target of the same bake file given to it as a named context (`sandbox_bake`).
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.model_columns import as_utc
from fact.core.sandbox_contract import STOCK_ARG
from fact.core.sandboxes import (
    LABEL_NAME,
    LABEL_PROJECT,
    LABEL_SANDBOX,
    SANDBOXES_SUBDIR,
    STOCK_FOLDER,
    STOCK_PROJECT,
    STOCK_SANDBOX,
    builds_on_stock,
    image_tag,
    stock_tag,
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


class SandboxError(RuntimeError):
    """A sandbox folder is missing or its image failed to build; the message names the project and the sandbox."""

    def __init__(self, message: str, sandbox: str) -> None:
        super().__init__(message)
        self.sandbox = sandbox


class DockerUnavailableError(RuntimeError):
    """`docker info` fails: a runner cannot serve the `docker` pool until it answers (it holds its slots meanwhile)."""


@dataclass(frozen=True)
class SandboxBuild:
    """What one sandbox image is built from, and its tag."""

    owner: str  # the tag's project part: the project's name, or `fact-stock` for the stock image
    name: str
    folder: Path  # its build context
    tag: str
    stock: str | None = None  # the stock image's tag it is built on (`FACT_STOCK_IMAGE`); None: it starts from another

    @property
    def is_stock(self) -> bool:
        return self.owner == STOCK_PROJECT

    @property
    def scope(self) -> str:
        """Its scope in GitHub's cache."""
        return f"fact-sandbox-{self.owner}-{self.name}"

    @property
    def labels(self) -> dict[str, str]:
        return {LABEL_SANDBOX: "true", LABEL_PROJECT: self.owner, LABEL_NAME: self.name}


def stock_build() -> SandboxBuild:
    """Return the stock image's build, from this fact's own folder."""
    return SandboxBuild(STOCK_PROJECT, STOCK_SANDBOX, STOCK_FOLDER, stock_tag(STOCK_FOLDER))


def sandbox_build(project: str, checkout: Path, name: str) -> SandboxBuild:
    """Return sandbox `name`'s build: the stock image's for `STOCK_SANDBOX`, else the project folder's in `checkout`."""
    if name == STOCK_SANDBOX:
        return stock_build()
    folder = checkout / SANDBOXES_SUBDIR / name
    stock = stock_tag(STOCK_FOLDER) if builds_on_stock(folder) else None
    return SandboxBuild(project, name, folder, image_tag(project, name, folder, STOCK_FOLDER), stock)


async def docker(args: list[str], cwd: Path, timeout: float = INSPECT_TIMEOUT_S) -> tuple[int, list[str]]:  # noqa: ASYNC109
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
    code, lines = await docker(["info", "--format", "{{.ServerVersion}}"], cwd, INFO_TIMEOUT_S)
    if code != 0:
        detail = " ".join(lines[-TAIL_LINES:]).strip()
        msg = (
            f"Docker is not available (`docker info` exited {code}: {detail}); a project uses the docker runner pool, "
            "so start Docker on this machine (Docker Desktop on Windows and macOS): the runner holds its docker pool's "
            "slots until `docker info` answers, and tries it again each config round"
        )
        raise DockerUnavailableError(msg)


async def image_id(tag: str, cwd: Path) -> str | None:
    """Return the id of the image `tag` names; None when there is none."""
    code, lines = await docker(["image", "inspect", "--format", "{{.Id}}", tag], cwd)
    return lines[-1].strip() if code == 0 and lines else None


def parse_created(text: str) -> datetime | None:
    """Parse Docker's `.Created` (RFC 3339, up to nanoseconds) as a UTC time; None when it is not one."""
    text = text.strip().replace("Z", "+00:00")
    head, dot, rest = text.partition(".")
    if dot:  # Python reads at most microseconds: keep 6 digits of the fraction, then the offset
        digits = len(rest) - len(rest.lstrip("0123456789"))
        text = f"{head}.{rest[:digits][:6].ljust(6, '0')}{rest[digits:]}"
    try:
        created = datetime.fromisoformat(text)
    except ValueError:
        return None
    return as_utc(created)


async def image_created(tag: str, cwd: Path) -> datetime | None:
    """Return when Docker says the image `tag` names was created; None when there is none."""
    code, lines = await docker(["image", "inspect", "--format", "{{.Created}}", tag], cwd)
    return parse_created(lines[-1]) if code == 0 and lines else None


async def remove_image(ref: str, cwd: Path) -> bool:
    """Remove the image `ref` (never by force); return whether it is gone (False while a container uses it)."""
    code, lines = await docker(["image", "rm", ref], cwd)
    return code == 0 or any("No such image" in line for line in lines)


def cache_args(cache: str | None, scope: str) -> list[str]:
    """Return the build's cache arguments: GitHub's cache, read and written in `scope`, and the image loaded."""
    if cache is None:
        return []
    if cache != GHA_CACHE:
        msg = f"unknown sandbox build cache {cache!r}"
        raise ValueError(msg)
    return ["--cache-from", f"type=gha,scope={scope}", "--cache-to", f"type=gha,mode=max,scope={scope}", "--load"]


def build_args(build: SandboxBuild, cache: str | None, *, no_cache: bool = False) -> list[str]:
    """Return `docker build`'s arguments for `build`, its context last."""
    args = ["build", "--progress=plain", "--tag", build.tag, *cache_args(cache, build.scope)]
    if no_cache:
        args.append("--no-cache")
    if build.stock is not None:
        args += ["--build-arg", f"{STOCK_ARG}={build.stock}"]
    for label, value in build.labels.items():
        args += ["--label", f"{label}={value}"]
    return [*args, str(build.folder)]


def _cause(tail: list[str]) -> str:
    """Return the output line saying why a build failed: its last `ERROR:` one, else its last one."""
    lines = [line for line in tail if line.strip()]
    errors = [line for line in lines if line.startswith("ERROR:")]
    return next(reversed(errors or lines), "no output")


async def run_build(build: SandboxBuild, args: list[str]) -> None:
    """Run `docker <args>` for `build`, its output to the log; raise `SandboxError` when it fails."""
    log.info("sandbox_build_started", project=build.owner, sandbox=build.name, tag=build.tag)
    proc = await spawn([DOCKER, *args], build.folder, build_env(None))
    tail: list[str] = []
    code = -1
    async for out in stream(proc, BUILD_TIMEOUT_S):
        if isinstance(out, ExecLine):
            log.info("sandbox_build_output", project=build.owner, sandbox=build.name, line=out.text)
            tail = [*tail[-(TAIL_LINES - 1) :], out.text]
        elif isinstance(out, ExecExit):
            code = out.exit_code
    if code != 0:
        head = f"project {build.owner}: sandbox {build.name!r} failed to build (exit {code})"
        # the cause on the first line, which is all a runner's hold says (`serving_holds.py`)
        raise SandboxError("\n".join([f"{head}: {_cause(tail)}", *tail]), build.name)
    log.info("sandbox_built", project=build.owner, sandbox=build.name, tag=build.tag)
