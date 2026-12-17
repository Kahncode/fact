"""
`fact cleanup` and `fact reset` in Docker: the sandbox images, run containers and volumes fact made, and nothing else.

What is fact's goes by its names and labels (`fact.core.sandboxes`): an image labeled `fact.sandbox=true` and tagged
`fact-sandbox/...` (another name for the same image is someone's and stays; an untagged one may be an image someone
built `FROM` a sandbox, which inherits every label, so it stays too), a container `fact-run-<run_id>` or labeled
`fact.run`, a volume `fact-ws-<run_id>` or labeled `fact.run`, a tools volume `fact-tools-...` or labeled `fact.tools`, a
repository cache volume (`fact-repos-...`) labeled `fact.repos=true`, by its label alone.
Anything else in Docker is never touched.

- `fact cleanup` removes the containers and volumes of the runs whose files it removes (every ended run, or those
  that ended before `--older-than`'s cutoff); a run that is open, or that the database does not know, keeps its
  sandbox. Then every sandbox image that no remaining project version names: a version names the tag of each
  folder under `.fact/sandboxes/` of its pin (`pinned/projects/<project>/<sha>`) that this cleanup keeps. Images are
  listed before the pins are read, and a worker builds an image only once its pin exists, so an image built meanwhile
  is never taken for an orphan. An image a remaining container still uses is kept. Then every harness volume
  (`fact-tools-harness-<sha>`, `fact.worker.runners.sandbox_harness`) whose factory SHA neither a remaining factory pin
  (`pinned/factory/<sha>`) nor this checkout's own SHA is, and every betterleaks volume
  (`fact-tools-betterleaks-<version>-<platform>`, `fact.worker.runners.sandbox_tools`) whose version neither a
  remaining factory pin's `fact.core.betterleaks.VERSION` nor this checkout's is. Docker's build cache is not
  pruned: its records carry no label, and `docker builder prune` would also remove the cache of builds that are not
  fact's. Then every repository cache volume no container mounts and no open run can use (`_clean_repos`); the next
  run fills a removed one again, so removing one costs that run time only.
- `fact reset` removes every one of them, every tools and repository cache volume included.

With Docker not running (or not installed) the sandbox part is skipped, said so, and the rest of the command goes on.
"""

import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from fact.cli.removal import Report
from fact.cli.sandbox_docker import Container, DockerCli, DockerError, Image, Volume
from fact.core import betterleaks
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.pins import FACTORY_SUBDIR, PROJECTS_SUBDIR, on_disk
from fact.core.pools import pool_key, pool_slug
from fact.core.sandboxes import (
    BETTERLEAKS_VOLUME_PREFIX,
    HARNESS_VOLUME_PREFIX,
    REPOS_VOLUME_PREFIX,
    SANDBOXES_SUBDIR,
    image_tag,
    stock_tag,
)
from fact.core.settings import Settings

SKIPPED = "sandbox cleanup skipped: Docker is not available"
BETTERLEAKS_MODULE = Path("core/src/fact/core/betterleaks.py")  # in a factory checkout: its pinned `VERSION`
_VERSION = re.compile(r'^VERSION = "([^"]+)"', re.MULTILINE)


def _action(call: Callable[[], None]) -> Callable[[], str | None]:
    def run() -> str | None:
        try:
            call()
        except DockerError as exc:
            return str(exc)
        return None

    return run


@dataclass(frozen=True)
class _Found:
    containers: list[Container]
    volumes: list[Volume]
    images: list[Image]
    others: list[Container]  # not fact's: never removed, but an image one uses stays
    harness: list[Volume]  # `fact-harness` installed at a factory SHA (`fact-tools-harness-<sha>`)
    betterleaks: list[Volume]  # the pinned betterleaks (`fact-tools-betterleaks-<version>-<platform>`)
    tools: list[Volume]  # every tools volume, those two and any other (`fact.tools`)
    repos: list[Volume]  # every repository cache volume (`fact.repos=true`)


def _list(docker: DockerCli, report: Report) -> _Found | None:
    """Fact's containers, volumes and images; None (and a note) when Docker cannot be asked."""
    try:
        docker.check()
        containers = docker.containers()
        volumes = docker.volumes()
        return _Found(
            [c for c in containers if c.run_id is not None],
            [v for v in volumes if v.run_id is not None],
            [i for i in docker.images() if i.is_facts],
            [c for c in containers if c.run_id is None],
            [v for v in volumes if v.name.startswith(HARNESS_VOLUME_PREFIX)],
            [v for v in volumes if v.name.startswith(BETTERLEAKS_VOLUME_PREFIX)],
            [v for v in volumes if v.is_tools and v.run_id is None],
            [v for v in volumes if v.is_repos and v.run_id is None],
        )
    except DockerError as exc:
        report.note(f"{SKIPPED} ({exc})")
        return None


def named_tags(settings: Settings, report: Report) -> set[str] | None:
    """
    Return the sandbox image tags of every project pin this cleanup keeps (those `report` has not removed).

    None when a pin's sandboxes cannot be read, so no image is taken for an orphan.
    """
    tags: set[str] = {stock_tag()}  # fact's stock light image, any project's light workspace
    root = settings.pinned_dir / PROJECTS_SUBDIR
    removed = set(report.removed)
    projects = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    try:
        for project in projects:
            for pin in sorted(p for p in project.iterdir() if p.is_dir()):
                if f"pinned/{PROJECTS_SUBDIR}/{project.name}/{pin.name}" in removed or pin.name.startswith("."):
                    continue  # removed by this cleanup, a `.trash-` leftover or a clone in progress
                sandboxes = pin / SANDBOXES_SUBDIR
                folders = sorted(f for f in sandboxes.iterdir() if f.is_dir()) if sandboxes.is_dir() else []
                tags |= {image_tag(project.name, folder.name, folder) for folder in folders}
    except OSError as exc:
        report.keep("sandbox images", f"a project pin's sandboxes cannot be read ({exc})")
        return None
    return tags


def factory_shas(settings: Settings, report: Report, own: str) -> set[str]:
    """Return the factory SHAs whose harness volume stays: each factory pin this cleanup keeps, and `own`."""
    removed = set(report.removed)
    pins = {pin.sha for pin in on_disk(settings.pinned_dir) if pin.project is None and pin.label not in removed}
    return pins | ({own} - {UNKNOWN})


def _clean_harness(settings: Settings, report: Report, docker: DockerCli, volumes: Iterable[Volume]) -> None:
    """Remove each harness volume of a factory SHA no remaining factory pin, nor this checkout, is."""
    keep = factory_shas(settings, report, factory_sha())
    for volume in volumes:
        label = f"harness volume {volume.name}"
        if volume.name.removeprefix(HARNESS_VOLUME_PREFIX) in keep:
            report.keep(label, "a remaining factory pin, or this checkout, is its version")
        else:
            why = "no remaining factory pin is its version"
            report.remove(label, why, _action(lambda n=volume.name: docker.remove_volume(n)))


def betterleaks_versions(settings: Settings, report: Report) -> set[str] | None:
    """
    Return the betterleaks versions whose volumes stay: each factory pin's this cleanup keeps, and this checkout's.

    A pin from before betterleaks was pinned names none. None when a pin's version cannot be read, so none is taken
    for an orphan.
    """
    removed = set(report.removed)
    versions = {betterleaks.VERSION}
    for pin in on_disk(settings.pinned_dir):
        if pin.project is not None or pin.label in removed:
            continue
        module = settings.pinned_dir / FACTORY_SUBDIR / pin.sha / BETTERLEAKS_MODULE
        try:
            text = module.read_text(encoding="utf-8") if module.is_file() else ""
        except OSError as exc:
            report.keep("betterleaks volumes", f"a factory pin's betterleaks version cannot be read ({exc})")
            return None
        versions |= set(_VERSION.findall(text))
    return versions


def _clean_betterleaks(settings: Settings, report: Report, docker: DockerCli, volumes: Iterable[Volume]) -> None:
    """Remove each betterleaks volume of a version no remaining factory pin, nor this checkout, pins."""
    volumes = list(volumes)
    if not volumes or (keep := betterleaks_versions(settings, report)) is None:
        return
    for volume in volumes:
        label = f"betterleaks volume {volume.name}"
        if any(volume.name.startswith(f"{BETTERLEAKS_VOLUME_PREFIX}{version}-") for version in keep):
            report.keep(label, "a remaining factory pin, or this checkout, pins its version")
        else:
            why = "no remaining factory pin pins its version"
            report.remove(label, why, _action(lambda n=volume.name: docker.remove_volume(n)))


def _clean_repos(
    report: Report, docker: DockerCli, volumes: Iterable[Volume], open_projects: Callable[[], Collection[str]]
) -> None:
    """
    Remove each repository cache volume no container mounts and no open run can use; the next run fills it again.

    Mounts are listed once the ended runs' containers are gone, so a cache only they mounted goes too. A run's cache
    is unmounted from its refresh to its container's start, so each cache of a project with an open run stays.
    """
    volumes = list(volumes)
    if not volumes:
        return
    try:
        mounted = docker.mounted_volumes()
    except DockerError as exc:
        report.keep("repository cache volumes", f"the volumes containers mount cannot be listed ({exc})")
        return
    busy = tuple(f"{REPOS_VOLUME_PREFIX}{pool_slug(pool_key(project, ''))}" for project in open_projects())
    for volume in volumes:
        label = f"repository cache volume {volume.name}"
        if volume.name in mounted:
            report.keep(label, "a container mounts it")
        elif volume.name.startswith(busy):
            report.keep(label, "a run of its project is open and may use it")
        else:
            why = "no container mounts it and no open run uses it: the next run fills it again"
            report.remove(label, why, _action(lambda n=volume.name: docker.remove_volume(n)))


def _in_use(image: Image, containers: Iterable[Container]) -> str | None:
    for container in containers:
        if container.image in (image.ref, image.id) or (
            image.id and image.id.removeprefix("sha256:") in container.image
        ):
            return container.name
    return None


def _remove_images(
    report: Report, docker: DockerCli, images: Iterable[tuple[Image, str]], containers: Collection[Container]
) -> None:
    """Remove each image (with why) no remaining container uses."""
    for image, why in images:
        if (user := _in_use(image, containers)) is not None:
            report.keep(f"sandbox image {image.ref}", f"container {user} still uses it")
            continue
        report.remove(f"sandbox image {image.ref}", why, _action(lambda r=image.ref: docker.remove_image(r)))


def _remove_runs(
    report: Report, docker: DockerCli, found: _Found, decide: Callable[[str], str | None]
) -> list[Container]:
    """Remove each container and volume `decide` gives a reason for (else keep it); return the containers left."""
    left = []
    for container in found.containers:
        why = decide(container.run_id or "")
        label = f"container {container.name}"
        if why is None:
            report.keep(label, f"run {container.run_id} is open, or ended after the cutoff, or unknown")
            left.append(container)
        elif not report.remove(label, why, _action(lambda n=container.name: docker.remove_container(n))):
            left.append(container)
    for volume in found.volumes:
        why = decide(volume.run_id or "")
        label = f"volume {volume.name}"
        if why is None:
            report.keep(label, f"run {volume.run_id} is open, or ended after the cutoff, or unknown")
        else:
            report.remove(label, why, _action(lambda n=volume.name: docker.remove_volume(n)))
    return left


def clean_sandboxes(
    settings: Settings,
    report: Report,
    docker: DockerCli,
    ended: dict[str, str],
    open_projects: Callable[[], Collection[str]] = frozenset,
) -> None:
    """
    `fact cleanup`'s sandbox part, after the pins and runs' files are cleaned (`report` says which pins went).

    `ended` maps each run whose files went (`fact.cli.retention.clean_ended_runs`) to why its sandbox goes;
    `open_projects` names the projects with an open run (`fact.cli.retention.open_projects`), whose caches stay.
    """
    found = _list(docker, report)
    if found is None:
        return
    containers = _remove_runs(report, docker, found, ended.get)
    _clean_harness(settings, report, docker, found.harness)
    _clean_betterleaks(settings, report, docker, found.betterleaks)
    _clean_repos(report, docker, found.repos, open_projects)
    tags = named_tags(settings, report)
    if tags is None:
        return
    doomed = []
    for image in found.images:
        if image.ref in tags:
            report.keep(f"sandbox image {image.ref}", "a remaining project version names it")
        else:
            doomed.append((image, "no remaining project version names it"))
    _remove_images(report, docker, doomed, [*containers, *found.others])


def reset_sandboxes(report: Report, docker: DockerCli) -> None:
    """`fact reset`'s sandbox part: every container, volume (tools and repository cache volumes too) and image fact made."""
    found = _list(docker, report)
    if found is None:
        return
    left = _remove_runs(report, docker, found, lambda _run: "`uv run fact reset` removes every sandbox")
    for volume in found.tools:
        why = "`uv run fact reset` removes every tools volume"
        report.remove(f"tools volume {volume.name}", why, _action(lambda n=volume.name: docker.remove_volume(n)))
    for volume in found.repos:
        why = "`uv run fact reset` removes every repository cache"
        what = f"repository cache volume {volume.name}"
        report.remove(what, why, _action(lambda n=volume.name: docker.remove_volume(n)))
    _remove_images(
        report,
        docker,
        ((i, "`uv run fact reset` removes every sandbox") for i in found.images),
        [*left, *found.others],
    )
