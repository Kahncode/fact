"""`fact cleanup` and `fact reset` against real Docker running Linux containers. Each test sees only what it made."""

import shutil
import subprocess
import uuid
from collections.abc import Iterator

import pytest
from fact.cli.removal import Report
from fact.cli.sandbox_cleanup import clean_sandboxes, reset_sandboxes
from fact.cli.sandbox_docker import Container, DockerCli, Image, Volume
from fact.core.sandboxes import LABEL_REPOS, LABEL_RUN, LABEL_SANDBOX, container_name, image_tag, volume_name
from fact.core.settings import Settings


def _linux_docker() -> bool:
    """Whether Docker is up and runs Linux containers (`docker info` OSType), as fact's sandboxes need."""
    if shutil.which("docker") is None:
        return False
    info = subprocess.run(
        ["docker", "info", "--format", "{{.OSType}}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return info.returncode == 0 and info.stdout.strip() == "linux"


# Skipped on the Windows CI runner (windows-latest): its Docker is up but runs Windows containers, which cannot build
# the Linux images below (`FROM scratch` fails), and GitHub's Windows runners cannot switch to Linux containers.
# Linux CI always runs this test, as does a Windows machine with Docker Desktop on Linux containers.
pytestmark = pytest.mark.skipif(not _linux_docker(), reason="needs Docker running Linux containers")


def _docker(*args: str, check: bool = True) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check).stdout  # noqa: S603, S607


class Scoped(DockerCli):
    """The real CLI, listing only this test's own resources, so the host's sandboxes are never touched."""

    def __init__(self, key: str) -> None:
        self.key = key

    def images(self) -> list[Image]:
        return [i for i in super().images() if self.key in i.repository]

    def containers(self) -> list[Container]:
        return [c for c in super().containers() if self.key in c.name]

    def volumes(self) -> list[Volume]:
        return [v for v in super().volumes() if self.key in v.name]


@pytest.fixture
def key() -> Iterator[str]:
    key = uuid.uuid4().hex[:8]
    yield key
    for run in (f"{key}-old", f"{key}-open", f"{key}-other"):
        _docker("rm", "--force", container_name(run), check=False)
        _docker("volume", "rm", "--force", volume_name(run), check=False)
    for cache in (f"fact-repos-{key}-unused", f"fact-repos-{key}-mounted", f"fact-repos-{key}-unlabeled"):
        _docker("volume", "rm", "--force", cache, check=False)
    images = _docker("image", "ls", "--format", "{{.Repository}}:{{.Tag}}", check=False).split()
    mine = [i for i in images if key in i]
    if mine:
        _docker("image", "rm", "--force", *mine, check=False)


def _build(settings: Settings, project: str, sha: str, marker: str) -> str:
    folder = settings.pinned_dir / "projects" / project / sha / ".fact" / "sandboxes" / "box"
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text("FROM scratch\nCOPY marker.txt /\n", encoding="utf-8")
    (folder / "marker.txt").write_text(marker, encoding="utf-8")
    tag = image_tag(project, "box", folder)
    _docker("build", "--quiet", "--tag", tag, "--label", f"{LABEL_SANDBOX}=true", str(folder))
    return tag


def _sandbox(run: str, image: str, cache: str) -> None:
    _docker("volume", "create", "--label", f"{LABEL_RUN}={run}", volume_name(run))
    mount = ["--mount", f"type=volume,source={cache},target=/repos,readonly"]
    _docker("create", "--name", container_name(run), "--label", f"{LABEL_RUN}={run}", *mount, image, "/marker.txt")


def _exists(*args: str) -> bool:
    return subprocess.run(["docker", *args], capture_output=True, check=False).returncode == 0  # noqa: S603, S607


def test_cleanup_and_reset_with_real_docker(settings: Settings, key: str) -> None:
    project = f"box{key}"
    old = _build(settings, project, "1" * 40, "old")
    new = _build(settings, project, "2" * 40, "new")
    other = f"{project}-not-facts:1"
    _docker("tag", new, other)  # the same image (and label) under a name fact did not make
    unused, mounted, unlabeled = (f"fact-repos-{key}-{name}" for name in ("unused", "mounted", "unlabeled"))
    for cache in (unused, mounted):
        _docker("volume", "create", "--label", f"{LABEL_REPOS}=true", cache)
    _docker("volume", "create", unlabeled)
    _sandbox(f"{key}-old", new, unused)  # its container goes first, so its cache is left unused
    _sandbox(f"{key}-open", new, mounted)
    report = Report(dry_run=False, echo=lambda _line: None)
    report.removed.append(f"pinned/projects/{project}/{'1' * 40}")

    clean_sandboxes(settings, report, Scoped(key), ended={f"{key}-old": "ended before the cutoff"})

    assert report.failures == 0
    assert not _exists("image", "inspect", old)
    assert _exists("image", "inspect", new)
    assert not _exists("container", "inspect", container_name(f"{key}-old"))
    assert not _exists("volume", "inspect", volume_name(f"{key}-old"))
    assert _exists("container", "inspect", container_name(f"{key}-open"))
    assert _exists("volume", "inspect", volume_name(f"{key}-open"))
    assert not _exists("volume", "inspect", unused)
    assert _exists("volume", "inspect", mounted)

    reset_sandboxes(report, Scoped(key))

    assert report.failures == 0
    assert not _exists("image", "inspect", new)
    assert not _exists("container", "inspect", container_name(f"{key}-open"))
    assert not _exists("volume", "inspect", volume_name(f"{key}-open"))
    assert _exists("image", "inspect", other)
    assert not _exists("volume", "inspect", mounted)
    assert _exists("volume", "inspect", unlabeled)
