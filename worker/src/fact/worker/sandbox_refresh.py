"""
The weekly build of a runner's sandbox images (`docs/spec/sandboxes.md`, When an image is built again).

An unchanged Dockerfile keeps its tag, so its image would keep the CLIs and packages of the day it was first built.
Every `CHECK_S`, the newest generation's runner looks at each image its served versions use (`builds`): one Docker
says was created a week ago or more (`MAX_AGE`) is built again under the same tag, without Docker's cache, the stock
image first and every image built on it after it whenever it was built again. It goes on in the background: runs keep
starting on the current image until the tag moves, and a run keeps the image it started with.

A build that fails leaves the current image in use. It is logged and notifies nobody, since nothing waits on it, and
the image is tried again once `RETRY_AFTER` has passed, and not before: when it failed is a file in
`<data_dir>/run/sandbox-builds/failed/`, so a restart of the runner waits too, and an image whose build after a new
stock image failed is still built the next day, though neither image is a week old by then. The image a build replaced is named by a file in `replaced/` there, and removed
(never by force) once no container uses it, tried again each check. An image's age is always Docker's, never the
process's memory: a restart only checks again.
"""

import asyncio
import hashlib
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.worker import sandboxes
from fact.worker.build_cache import prune_build_cache
from fact.worker.config_versions import ConfigVersions
from fact.worker.generation import Served, still_newest
from fact.worker.project_version import ProjectWorkflows
from fact.worker.runner_pools import RunnerPools
from fact.worker.sandbox_builds import MAX_AGE, build_image
from fact.worker.sandboxes import SandboxBuild, SandboxError, sandbox_build, stock_build

log = get_logger(__name__)

CHECK_S = 3600.0  # how often the runner looks for images a week old
RETRY_AFTER = timedelta(days=1)  # after a weekly build that failed
STATE_SUBDIR = Path("run") / "sandbox-builds"  # in `data_dir`: `failed/<key>` (when), `replaced/<image id>`


class DockerImages:
    """The Docker calls the weekly build makes, run in `cwd`."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd

    async def created(self, tag: str) -> datetime | None:
        return await sandboxes.image_created(tag, self.cwd)

    async def image_id(self, tag: str) -> str | None:
        return await sandboxes.image_id(tag, self.cwd)

    async def build(self, build: SandboxBuild) -> None:
        await build_image(build, None, no_cache=True)

    async def remove(self, ref: str) -> bool:
        return await sandboxes.remove_image(ref, self.cwd)

    async def prune_cache(self) -> None:
        await prune_build_cache(self.cwd)


def served_builds(versions: Iterable[ProjectWorkflows]) -> list[SandboxBuild]:
    """Return the build of each image the versions use, and of the stock image one is built on."""
    found: list[SandboxBuild] = []
    for version in versions:
        for name, tag in version.sandbox_images.items():
            build = sandbox_build(version.project, version.checkout, name)
            if build.tag != tag:  # not this fact's stock image: the generation that loaded it builds it
                continue
            found.append(build)
            if build.stock is not None:
                found.append(stock_build())
    return found


def _key(tag: str) -> str:
    return hashlib.sha256(tag.encode()).hexdigest()[:16]


class SandboxRefresh:
    """Build each served image again once Docker says it is a week old, in the background."""

    def __init__(
        self,
        data_dir: Path,
        builds: Callable[[], Iterable[SandboxBuild]],
        *,
        docker: DockerImages | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        enabled: Callable[[], bool] = lambda: True,
    ) -> None:
        self._state = data_dir / STATE_SUBDIR
        self._builds, self._now, self._enabled = builds, now, enabled
        self._docker = docker or DockerImages(data_dir)

    async def run(self, interval: float = CHECK_S) -> None:
        """Check every `interval` seconds until canceled; a failed check is logged and the next one goes on."""
        while True:
            try:
                if self._enabled():
                    await self.check()
            except Exception as exc:  # noqa: BLE001 - nothing waits on it: the next check tries again
                log.warning("sandbox_refresh_failed", error=str(exc))
            await asyncio.sleep(interval)

    async def check(self) -> None:
        """Build again each image a week old (the stock image first), then remove the replaced ones and prune the cache."""
        unique = {build.tag: build for build in self._builds()}
        stock_built = any_built = False
        for build in sorted(unique.values(), key=lambda b: not b.is_stock):
            if await self._due(build, stock_built=stock_built):
                built = await self._build(build)
                any_built = any_built or built
                stock_built = stock_built or (built and build.is_stock)
        await self._remove_replaced()
        if any_built:
            await self._docker.prune_cache()

    async def _due(self, build: SandboxBuild, *, stock_built: bool) -> bool:
        created = await self._docker.created(build.tag)
        if created is None:  # gone: the next load of its version builds it
            return False
        failed = self._failed_at(build.tag)
        if failed is not None:  # its build is still owed, whatever made it due (a new stock image too)
            return self._now() - failed >= RETRY_AFTER
        return self._now() - created >= MAX_AGE or (stock_built and build.stock is not None)

    async def _build(self, build: SandboxBuild) -> bool:
        old = await self._docker.image_id(build.tag)
        log.info("sandbox_rebuild_started", project=build.owner, sandbox=build.name, tag=build.tag)
        try:
            await self._docker.build(build)
        except SandboxError as exc:
            log.warning("sandbox_rebuild_failed", project=build.owner, sandbox=build.name, error=str(exc))
            self._write(self._state / "failed" / _key(build.tag), self._now().isoformat())
            return False
        (self._state / "failed" / _key(build.tag)).unlink(missing_ok=True)
        new = await self._docker.image_id(build.tag)
        if old is not None and new != old:
            self._write(self._state / "replaced" / old.removeprefix("sha256:"), build.tag)
        log.info("sandbox_rebuilt", project=build.owner, sandbox=build.name, tag=build.tag)
        return True

    def _failed_at(self, tag: str) -> datetime | None:
        path = self._state / "failed" / _key(tag)
        try:
            return datetime.fromisoformat(path.read_text(encoding="utf-8").strip())
        except OSError, ValueError:
            return None

    async def _remove_replaced(self) -> None:
        folder = self._state / "replaced"
        for path in sorted(folder.iterdir()) if folder.is_dir() else []:
            if await self._docker.remove(f"sha256:{path.name}"):
                path.unlink(missing_ok=True)
                log.info("sandbox_replaced_removed", image=path.name)

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


async def refresh_served(settings: Settings, pools: RunnerPools, served: Served, versions: ConfigVersions) -> None:
    """Build again the images a runner's versions use once a week old, while it serves a `docker` pool, newest."""
    await SandboxRefresh(
        settings.data_dir,
        lambda: served_builds([*versions.current.values(), *versions.draining.values()]),
        enabled=lambda: bool(pools.docker) and still_newest(settings, served),
    ).run()
