"""
What fact versions leave in Docker: the sandbox images and tools volumes nothing that stays uses.

Shared by `fact cleanup` (`fact.cli.sandbox_cleanup`) and a runner's own cleanup (`fact.cli.leftovers`), each saying
what its remaining versions keep (`Kept`):

- a harness volume (`fact-tools-harness-<sha>`, `fact.worker.runners.sandbox_harness`) stays while its factory SHA is
  one of a remaining version's (a factory pin `pinned/factory/<sha>`, an installed runner's `versions/<sha>`, this
  checkout's own SHA);
- a betterleaks volume (`fact-tools-betterleaks-<version>-<platform>`, `fact.worker.runners.sandbox_tools`) while its
  version is one a remaining version pins (`fact.core.betterleaks.VERSION`); when one cannot be read, every one stays;
- a sandbox image while a remaining version names its tag (`fact.cli.sandbox_tags`): its stock image, and the tag of
  each folder under `.fact/sandboxes/` of a remaining project pin (`pinned/projects/<project>/<sha>`) built on it. Images are listed before the pins are read, and a
  worker builds an image only once its pin exists, so an image built meanwhile is never taken for an orphan. An image
  a remaining container still uses is kept too.
"""

import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from fact.cli.removal import Report
from fact.cli.sandbox_docker import Container, DockerCli, DockerError, Image, Volume
from fact.core import betterleaks
from fact.core.factory_sha import UNKNOWN
from fact.core.pins import FACTORY_SUBDIR, on_disk
from fact.core.sandboxes import (
    BETTERLEAKS_VOLUME_PREFIX,
    HARNESS_VOLUME_PREFIX,
)
from fact.core.settings import Settings

BETTERLEAKS_MODULE = Path("core/src/fact/core/betterleaks.py")  # in a factory checkout: its pinned `VERSION`
_VERSION = re.compile(r'^VERSION = "([^"]+)"', re.MULTILINE)


def docker_action(call: Callable[[], None]) -> Callable[[], str | None]:
    """Return `call` as a removal: the Docker error it raised, or None."""

    def run() -> str | None:
        try:
            call()
        except DockerError as exc:
            return str(exc)
        return None

    return run


@dataclass(frozen=True)
class Kept:
    """What the remaining versions use in Docker; None: it cannot be told, so every one of them stays."""

    factory: set[str]  # factory SHAs: their harness volumes
    betterleaks: set[str] | None  # betterleaks versions: their volumes
    tags: set[str] | None  # sandbox image tags


def factory_shas(settings: Settings, report: Report, own: str) -> set[str]:
    """Return the factory SHAs whose harness volume stays: each factory pin this cleanup keeps, and `own`."""
    removed = set(report.removed)
    pins = {pin.sha for pin in on_disk(settings.pinned_dir) if pin.project is None and pin.label not in removed}
    return pins | ({own} - {UNKNOWN})


def pinned_betterleaks(modules: Iterable[Path], report: Report) -> set[str] | None:
    """
    Return the betterleaks versions whose volumes stay: each module's (a version's `betterleaks.py`), and this one's.

    A version from before betterleaks was pinned names none. None when a module cannot be read, so none is taken
    for an orphan.
    """
    versions = {betterleaks.VERSION}
    for module in modules:
        try:
            text = module.read_text(encoding="utf-8") if module.is_file() else ""
        except OSError as exc:
            report.keep("betterleaks volumes", f"a version's betterleaks version cannot be read ({exc})")
            return None
        versions |= set(_VERSION.findall(text))
    return versions


def betterleaks_versions(settings: Settings, report: Report) -> set[str] | None:
    """Return the betterleaks versions of every factory pin this cleanup keeps, and this checkout's."""
    removed = set(report.removed)
    pins = [p for p in on_disk(settings.pinned_dir) if p.project is None and p.label not in removed]
    return pinned_betterleaks((settings.pinned_dir / FACTORY_SUBDIR / p.sha / BETTERLEAKS_MODULE for p in pins), report)


def clean_harness(report: Report, docker: DockerCli, volumes: Iterable[Volume], keep: Collection[str]) -> None:
    """Remove each harness volume of a factory SHA no remaining version is."""
    for volume in volumes:
        label = f"harness volume {volume.name}"
        if volume.name.removeprefix(HARNESS_VOLUME_PREFIX) in keep:
            report.keep(label, "a remaining version, or this checkout, is its version")
        else:
            why = "no remaining version is its version"
            report.remove(label, why, docker_action(lambda n=volume.name: docker.remove_volume(n)))


def clean_betterleaks(
    report: Report, docker: DockerCli, volumes: Iterable[Volume], keep: Collection[str] | None
) -> None:
    """Remove each betterleaks volume of a version no remaining version, nor this checkout, pins."""
    if keep is None:
        return
    for volume in volumes:
        label = f"betterleaks volume {volume.name}"
        if any(volume.name.startswith(f"{BETTERLEAKS_VOLUME_PREFIX}{version}-") for version in keep):
            report.keep(label, "a remaining version, or this checkout, pins its version")
        else:
            why = "no remaining version pins its version"
            report.remove(label, why, docker_action(lambda n=volume.name: docker.remove_volume(n)))


def _in_use(image: Image, containers: Iterable[Container]) -> str | None:
    for container in containers:
        if container.image in (image.ref, image.id) or (
            image.id and image.id.removeprefix("sha256:") in container.image
        ):
            return container.name
    return None


def remove_images(
    report: Report, docker: DockerCli, images: Iterable[tuple[Image, str]], containers: Collection[Container]
) -> None:
    """Remove each image (with why) no remaining container uses."""
    for image, why in images:
        if (user := _in_use(image, containers)) is not None:
            report.keep(f"sandbox image {image.ref}", f"container {user} still uses it")
            continue
        report.remove(f"sandbox image {image.ref}", why, docker_action(lambda r=image.ref: docker.remove_image(r)))


def clean_images(
    report: Report, docker: DockerCli, images: Iterable[Image], tags: set[str] | None, containers: Collection[Container]
) -> None:
    """Remove each sandbox image no remaining project version names and no remaining container uses."""
    if tags is None:
        return
    doomed = []
    for image in images:
        if image.ref in tags:
            report.keep(f"sandbox image {image.ref}", "a remaining project version names it")
        else:
            doomed.append((image, "no remaining project version names it"))
    remove_images(report, docker, doomed, containers)
