"""
The `docker` CLI as `fact cleanup` and `fact reset` see it (`fact.cli.sandbox_cleanup`): images, containers, volumes.

It lists everything; which of it is fact's goes by its names and labels (`fact.core.sandboxes`).
"""

import subprocess
from dataclasses import dataclass
from datetime import datetime

from fact.core.light_sandbox import END_SESSION, LABEL_LIGHT, LIGHT_PREFIX, SESSIONS
from fact.core.sandboxes import (
    CONTAINER_PREFIX,
    IMAGE_PREFIX,
    LABEL_REPOS,
    LABEL_RUN,
    LABEL_SANDBOX,
    LABEL_TOOLS,
    TOOLS_VOLUME_PREFIX,
    VOLUME_PREFIX,
)

DOCKER = "docker"  # the CLI, found on PATH
TIMEOUT_S = 300.0
_NONE = "<none>"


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
    tools_label: str = ""  # its `fact.tools` label: the tool a tools volume holds
    repos_label: str = ""  # its `fact.repos` label: `true` on a repository cache volume

    @property
    def run_id(self) -> str | None:
        return _run_id(self.name, self.run_label, VOLUME_PREFIX)

    @property
    def is_tools(self) -> bool:
        """A tools volume fact fills (`fact-tools-<tool>-...`), by its `fact.tools` label or its name."""
        return bool(self.tools_label) or self.name.startswith(TOOLS_VOLUME_PREFIX)

    @property
    def is_repos(self) -> bool:
        """A repository cache volume (`fact-repos-...`), by its `fact.repos` label alone: a name is anyone's."""
        return self.repos_label == "true"


@dataclass(frozen=True)
class LightContainer:
    name: str
    pool: str  # its `fact.light` label: the pool's key
    state: str  # `running`, `exited`, ...


def _fields(line: str, count: int) -> list[str]:
    """Split a tab-separated listing line into exactly `count` fields (an empty label prints nothing)."""
    return [*line.split("\t"), *([""] * count)][:count]


def _created(text: str) -> datetime:
    """Parse Docker's `CreatedAt` (`2026-12-17 16:57:18 +0100 CET`), whose zone name only repeats the offset."""
    try:
        return datetime.strptime(" ".join(text.split()[:3]), "%Y-%m-%d %H:%M:%S %z")
    except ValueError as exc:
        msg = f"unreadable creation time {text!r}"
        raise DockerError(msg) from exc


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

    def created_containers(self, image_prefix: str) -> list[tuple[Container, datetime]]:
        """Return each container, running or stopped, whose image starts with `image_prefix`, and when it was made."""
        fmt = f'{{{{.Names}}}}\t{{{{.Label "{LABEL_RUN}"}}}}\t{{{{.Image}}}}\t{{{{.CreatedAt}}}}'
        rows = [_fields(line, 4) for line in self._docker("ps", "--all", "--no-trunc", "--format", fmt)]
        return [(Container(*row[:3]), _created(row[3])) for row in rows if row[2].startswith(image_prefix)]

    def created_images(self, prefix: str) -> list[tuple[str, datetime]]:
        """Return the `repository:tag` of each image starting with `prefix`, and when it was made."""
        rows = [
            _fields(line, 2)
            for line in self._docker("image", "ls", "--format", "{{.Repository}}:{{.Tag}}\t{{.CreatedAt}}")
        ]
        return [(ref, _created(at)) for ref, at in rows if ref.startswith(prefix)]

    def volumes(self) -> list[Volume]:
        fmt = f'{{{{.Name}}}}\t{{{{.Label "{LABEL_RUN}"}}}}\t{{{{.Label "{LABEL_TOOLS}"}}}}\t{{{{.Label "{LABEL_REPOS}"}}}}'
        return [Volume(*_fields(line, 4)) for line in self._docker("volume", "ls", "--format", fmt)]

    def mounted_volumes(self) -> set[str]:
        """Return the name of every volume a container mounts, running or stopped (Docker's `dangling=false`)."""
        return set(self._docker("volume", "ls", "--filter", "dangling=false", "--format", "{{.Name}}"))

    def light_containers(self) -> list[LightContainer]:
        """Every shared light container (`fact.core.light_sandbox`), by its label or its name, with its state."""
        fmt = f'{{{{.Names}}}}\t{{{{.Label "{LABEL_LIGHT}"}}}}\t{{{{.State}}}}'
        found = [LightContainer(*_fields(line, 3)) for line in self._docker("ps", "--all", "--format", fmt)]
        return [c for c in found if c.pool or c.name.startswith(LIGHT_PREFIX)]

    def sessions(self, container: str) -> list[str]:
        """Every session folder's name in a running shared light container."""
        return self._docker("exec", container, "/bin/sh", "-c", 'ls -1A "$0"', str(SESSIONS))

    def stored_sessions(self, container: str) -> list[str]:
        """Every session folder's name in a stopped shared light container, listed by a throwaway one sharing its volume."""
        image = self._docker("inspect", "--format", "{{.Image}}", container)[0]
        listing = ["--rm", "--volumes-from", container, "--entrypoint", "/bin/sh", image, "-c", 'ls -1A "$0"']
        return self._docker("run", *listing, str(SESSIONS))

    def end_session(self, container: str, folder: str) -> None:
        """End a session's processes and delete its folder in a running shared light container (`END_SESSION`)."""
        self._docker("exec", container, "/bin/sh", "-c", END_SESSION, str(SESSIONS / folder))

    def remove_light(self, name: str) -> None:
        """Remove a shared light container and its volume, named as it."""
        self._docker("rm", "--force", "--volumes", name)
        if name in self._docker("volume", "ls", "--quiet"):
            self._docker("volume", "rm", name)

    def remove_container(self, name: str) -> None:
        self._docker("rm", "--force", "--volumes", name)

    def remove_volume(self, name: str) -> None:
        self._docker("volume", "rm", name)

    def remove_image(self, ref: str) -> None:
        self._docker("image", "rm", ref)


def default_docker() -> DockerCli:
    return DockerCli()
