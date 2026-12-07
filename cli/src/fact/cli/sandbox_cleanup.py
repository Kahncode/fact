"""
`fact cleanup` and `fact reset` in Docker: the sandbox images, run containers and volumes fact made, and nothing else.

What is fact's goes by its names and labels (`fact.core.sandboxes`): an image labeled `fact.sandbox=true` and tagged
`fact-sandbox/...` (another name for the same image is someone's and stays; an untagged one may be an image someone
built `FROM` a sandbox, which inherits every label, so it stays too), a container `fact-run-<run_id>` or labeled
`fact.run`, a volume `fact-ws-<run_id>` or labeled `fact.run`. Anything else in Docker is never touched.

- `fact cleanup` removes the containers and volumes of the runs whose files it removes (every ended run, or those
  that ended before `--older-than`'s cutoff); a run that is open, or that the database does not know, keeps its
  sandbox. Then every sandbox image that no remaining project version names: a version names the tag of each
  folder under `.fact/sandboxes/` of its pin (`pinned/projects/<project>/<sha>`) that this cleanup keeps. Images are
  listed before the pins are read, and a worker builds an image only once its pin exists, so an image built meanwhile
  is never taken for an orphan. An image a remaining container still uses is kept. Then every harness volume
  (`fact-tools-harness-<sha>`, `fact.worker.runners.sandbox_harness`) whose factory SHA neither a remaining factory pin
  (`pinned/factory/<sha>`) nor this checkout's own SHA is. Docker's build cache is not
  pruned: its records carry no label, and `docker builder prune` would also remove the cache of builds that are not
  fact's.
- `fact reset` removes every one of them.

With Docker not running (or not installed) the sandbox part is skipped, said so, and the rest of the command goes on.
"""

import subprocess
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass

from fact.cli.removal import Report
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.pins import PROJECTS_SUBDIR, on_disk
from fact.core.sandboxes import (
    CONTAINER_PREFIX,
    HARNESS_VOLUME_PREFIX,
    IMAGE_PREFIX,
    LABEL_RUN,
    LABEL_SANDBOX,
    SANDBOXES_SUBDIR,
    VOLUME_PREFIX,
    image_tag,
    stock_tag,
)
from fact.core.settings import Settings

DOCKER = "docker"  # the CLI, found on PATH
TIMEOUT_S = 300.0
_NONE = "<none>"
SKIPPED = "sandbox cleanup skipped: Docker is not available"


class DockerError(RuntimeError):
    """A `docker` command could not run or failed."""


@dataclass(frozen=True)
class Image:
    repository: str
    tag: str
    id: str
    labeled: bool  # carries `fact.sandbox=true`

    @property
    def ref(self) -> str:
        """`repository:tag`, or the image id for an untagged one."""
        return self.id if _NONE in (self.repository, self.tag) else f"{self.repository}:{self.tag}"

    @property
    def is_facts(self) -> bool:
        """Labeled as fact's and named `fact-sandbox/...`: a label alone also follows a re-tag or a `FROM`."""
        return self.labeled and self.repository.startswith(IMAGE_PREFIX)


def _run_id(name: str, label: str, prefix: str) -> str | None:
    """Return the run a container or volume belongs to (its `fact.run` label, else its name); None: not fact's."""
    if label:
        return label
    return name.removeprefix(prefix) or None if name.startswith(prefix) else None


@dataclass(frozen=True)
class Container:
    name: str
    run_label: str
    image: str

    @property
    def run_id(self) -> str | None:
        return _run_id(self.name, self.run_label, CONTAINER_PREFIX)


@dataclass(frozen=True)
class Volume:
    name: str
    run_label: str

    @property
    def run_id(self) -> str | None:
        return _run_id(self.name, self.run_label, VOLUME_PREFIX)


def _fields(line: str, count: int) -> list[str]:
    """Split a tab-separated listing line into exactly `count` fields (an empty label prints nothing)."""
    return [*line.split("\t"), *([""] * count)][:count]


class DockerCli:
    """The `docker` CLI: lists everything (callers keep only fact's), removes by name; errors as `DockerError`."""

    def _docker(self, *args: str) -> list[str]:
        try:
            result = subprocess.run(  # noqa: S603 - an argument list, no shell
                [DOCKER, *args],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                text=True,
                timeout=TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DockerError(str(exc)) from exc
        if result.returncode != 0:
            msg = (
                f"`docker {' '.join(args[:2])}` exited {result.returncode}: {(result.stderr or result.stdout).strip()}"
            )
            raise DockerError(msg)
        return [line for line in result.stdout.splitlines() if line.strip()]

    def check(self) -> None:
        self._docker("info", "--format", "{{.ServerVersion}}")

    def images(self) -> list[Image]:
        fmt = "{{.Repository}}\t{{.Tag}}\t{{.ID}}"
        labeled = {
            tuple(_fields(line, 3))
            for line in self._docker("image", "ls", "--filter", f"label={LABEL_SANDBOX}=true", "--format", fmt)
        }
        found = []
        for line in self._docker("image", "ls", "--format", fmt):
            repository, tag, image_id = _fields(line, 3)
            found.append(Image(repository, tag, image_id, (repository, tag, image_id) in labeled))
        return found

    def containers(self) -> list[Container]:
        lines = self._docker(
            "ps", "--all", "--no-trunc", "--format", f'{{{{.Names}}}}\t{{{{.Label "{LABEL_RUN}"}}}}\t{{{{.Image}}}}'
        )
        return [Container(*_fields(line, 3)) for line in lines]

    def volumes(self) -> list[Volume]:
        lines = self._docker("volume", "ls", "--format", f'{{{{.Name}}}}\t{{{{.Label "{LABEL_RUN}"}}}}')
        return [Volume(*_fields(line, 2)) for line in lines]

    def remove_container(self, name: str) -> None:
        self._docker("rm", "--force", "--volumes", name)

    def remove_volume(self, name: str) -> None:
        self._docker("volume", "rm", name)

    def remove_image(self, ref: str) -> None:
        self._docker("image", "rm", ref)


def default_docker() -> DockerCli:
    return DockerCli()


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


def clean_sandboxes(settings: Settings, report: Report, docker: DockerCli, ended: dict[str, str]) -> None:
    """
    `fact cleanup`'s sandbox part, after the pins and runs' files are cleaned (`report` says which pins went).

    `ended` maps each run whose files went (`fact.cli.retention.clean_ended_runs`) to why its sandbox goes.
    """
    found = _list(docker, report)
    if found is None:
        return
    containers = _remove_runs(report, docker, found, ended.get)
    _clean_harness(settings, report, docker, found.harness)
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
    """`fact reset`'s sandbox part: every container, volume and image fact made."""
    found = _list(docker, report)
    if found is None:
        return
    left = _remove_runs(report, docker, found, lambda _run: "`uv run fact reset` removes every sandbox")
    _remove_images(
        report,
        docker,
        ((i, "`uv run fact reset` removes every sandbox") for i in found.images),
        [*left, *found.others],
    )
