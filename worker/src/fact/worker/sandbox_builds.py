"""
A version's sandbox images: built from its home checkout when a runner loads it, never by a run.

Each sandbox the version's workflows name (`version_checks.sandbox_names`) is built once per tag (`fact.core.sandboxes`:
its folder's hash, with the stock folder's for an image built on the stock image); a tag that already exists is reused.
The stock image goes first, whenever one of them is or builds on it. A project image that is built is then checked for
what fact needs in a sandbox (`sandbox_needs`): one lacking any of it is removed and refused, as a failed build is, so
the next load builds and checks it again.

In a GitHub runners job (`cache="gha"`) every image comes from GitHub's cache, so one whose layers are more than a week
old (`MAX_AGE`, by Docker's `.Created`) is built again at once without the cache, which writes fresh layers there. On a
runner the weekly build goes on in the background instead (`sandbox_refresh`), and a load that built an image then prunes
the build cache where Docker is fact's alone (`build_cache`). The name-to-tag map lives in the
worker process: every load computes it again, so losing it costs only the `docker image inspect` calls.
"""

from collections.abc import Collection, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.sandboxes import SANDBOXES_SUBDIR
from fact.worker.build_cache import prune_build_cache
from fact.worker.container_check import check_containers
from fact.worker.runners.docker_failures import daemon_failed
from fact.worker.sandbox_bake import bake
from fact.worker.sandbox_needs import missing_requirements, requirements_message
from fact.worker.sandboxes import (
    DockerUnavailableError,
    SandboxBuild,
    SandboxError,
    build_args,
    check_docker,
    image_created,
    image_id,
    remove_image,
    run_build,
    sandbox_build,
    stock_build,
)

log = get_logger(__name__)

MAX_AGE = timedelta(days=7)  # an image older than this is built again, without Docker's cache


async def build_image(build: SandboxBuild, cache: str | None, *, no_cache: bool = False) -> None:
    """Build one image: in a GitHub runners job, one built on the stock image with `docker buildx bake`."""
    if cache is not None and build.stock is not None:
        await bake(build, stock_build(), no_cache=no_cache)
    else:
        await run_build(build, build_args(build, cache, no_cache=no_cache))


def builds_in_order(project: str, checkout: Path, names: Collection[str]) -> list[SandboxBuild]:
    """Return each named sandbox's build, the stock image first (added when one builds on it)."""
    builds = [sandbox_build(project, checkout, name) for name in sorted(set(names))]
    if any(b.stock is not None for b in builds) and not any(b.is_stock for b in builds):
        builds.append(stock_build())
    return sorted(builds, key=lambda b: not b.is_stock)


async def _check(build: SandboxBuild, clis: Collection[str]) -> None:
    """Refuse a project image lacking what fact needs, removed first so the next load builds and checks it again."""
    missing = await missing_requirements(build, clis)
    if missing:
        await remove_image(build.tag, build.folder)
        raise SandboxError(requirements_message(build, missing), build.name)


async def _renew_if_old(build: SandboxBuild, cache: str, now: datetime) -> None:
    """In a GitHub runners job: build `build` again without the cache when its layers from it are a week old."""
    created = await image_created(build.tag, build.folder)
    if created is not None and now - created >= MAX_AGE:
        log.info("sandbox_cache_old", project=build.owner, sandbox=build.name, created=created.isoformat())
        await build_image(build, cache, no_cache=True)


async def _build(build: SandboxBuild, clis: Collection[str], cache: str | None) -> None:
    """
    Build `build` and check it, a failure that is Docker's raised as `DockerUnavailableError`, never the project's.

    A build takes minutes and may hang for its whole hour on a Docker that starts no container, so one is tried first,
    and again after a failure, unless the build's error already says that Docker failed (it may work again by then).
    """
    await check_containers(build.folder, "build")
    try:
        await build_image(build, cache)
        if not build.is_stock:
            await _check(build, clis)
    except SandboxError as exc:
        cause = str(exc).splitlines()[0]
        if daemon_failed([cause]):
            msg = f"Docker failed while an image was being built, which is tried again: {cause}"
            raise DockerUnavailableError(msg) from exc
        await check_containers(build.folder, "build")
        raise


async def _ensure(build: SandboxBuild, clis: Collection[str], cache: str | None) -> bool:
    """Build `build` and check it, unless its image exists; return whether it was built."""
    if await image_id(build.tag, build.folder) is not None:
        log.info("sandbox_reused", project=build.owner, sandbox=build.name, tag=build.tag)
        return False
    await _build(build, clis, cache)
    if cache is not None:
        await _renew_if_old(build, cache, datetime.now(UTC))
    return True


async def build_sandboxes(
    project: str, checkout: Path, needs: Mapping[str, Collection[str]], cache: str | None = None
) -> Mapping[str, str]:
    """
    Build each sandbox of `checkout` in `needs` whose tag does not exist yet; return each name's tag.

    `needs` maps each sandbox name to the CLIs of the harnesses run in it (`sandbox_needs.harness_clis`). `cache`:
    `GHA_CACHE` to build with GitHub's cache (a GitHub runners job), else Docker's local one.

    Raise `DockerUnavailableError` when Docker does not work, before a build or during it, and `SandboxError` for a
    missing folder, a build that fails for its own reasons or an image lacking what fact needs.
    """
    builds = builds_in_order(project, checkout, needs)
    for build in builds:
        if not build.is_stock and not build.folder.is_dir():
            msg = f"project {project}: sandbox {build.name!r} has no folder {SANDBOXES_SUBDIR.as_posix()}/{build.name}/"
            raise SandboxError(msg, build.name)
    if not builds:
        return {}
    await check_docker(checkout)
    built = [await _ensure(build, needs.get(build.name, ()), cache) for build in builds]
    if any(built) and cache is None:  # a GitHub runners job's machine is thrown away
        await prune_build_cache(checkout)
    return {build.name: build.tag for build in builds if build.name in needs}
