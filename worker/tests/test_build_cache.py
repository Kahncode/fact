"""A runner prunes its build cache after a build pass, on rootless Docker alone, and never fails the build for it."""

from pathlib import Path

import pytest
from fact.worker import sandbox_builds, sandboxes
from fact.worker.sandboxes import SandboxBuild

ROOTLESS = '{"NCPU":12,"MemTotal":33285996544,"SecurityOptions":["name=seccomp,profile=builtin","name=rootless"]}'
DESKTOP = '{"NCPU":8,"MemTotal":8321499136,"OperatingSystem":"Docker Desktop","SecurityOptions":["name=cgroupns"]}'
SYSTEM = '{"NCPU":4,"MemTotal":16765788160,"OperatingSystem":"Debian GNU/Linux 13","SecurityOptions":["name=apparmor"]}'


class FakeDocker:
    """The `docker` CLI: its images, and the prunes it was asked."""

    def __init__(self, info: str, prune_code: int = 0) -> None:
        self.info, self.prune_code = info, prune_code
        self.images: set[str] = set()
        self.prunes: list[list[str]] = []

    async def docker(self, args: list[str], _cwd: Path, _timeout: float = 0) -> tuple[int, list[str]]:
        if args[:2] == ["image", "inspect"]:
            return (0, ["sha256:1"]) if args[-1] in self.images else (1, ["No such image"])
        if args == ["info", "--format", "{{json .}}"]:
            return 0, ["WARNING: No io.max (rbps) support", self.info]
        if args == ["builder", "prune", "--help"]:
            return 0, ["      --keep-storage bytes   Amount of disk space to keep for cache"]
        if args[:2] == ["builder", "prune"]:
            self.prunes.append(args[3:])
            return self.prune_code, ["Total reclaimed space: 1.2GB"]
        return 0, []

    async def build(self, build: SandboxBuild, _cache: str | None, **_kw: object) -> None:
        self.images.add(build.tag)


async def _load(docker: FakeDocker, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = checkout / ".fact" / "sandboxes" / "box"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    async def nothing_missing(_build: SandboxBuild, _clis: object) -> list[str]:
        return []

    monkeypatch.setattr(sandboxes, "docker", docker.docker)
    monkeypatch.setattr(sandbox_builds, "build_image", docker.build)
    monkeypatch.setattr(sandbox_builds, "missing_requirements", nothing_missing)
    assert set(await sandbox_builds.build_sandboxes("acme", checkout, {"box": ()})) == {"box"}


async def test_a_load_that_built_an_image_prunes_and_one_that_built_none_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker = FakeDocker(ROOTLESS)
    await _load(docker, tmp_path, monkeypatch)
    pruned = [["--filter", "until=168h"], ["--keep-storage", "20000000000"]]
    assert docker.prunes == pruned

    await _load(docker, tmp_path, monkeypatch)  # the image is there
    assert docker.prunes == pruned


@pytest.mark.parametrize("info", [DESKTOP, SYSTEM])
async def test_a_docker_that_is_not_fact_s_alone_is_never_pruned(
    info: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker = FakeDocker(info)
    await _load(docker, tmp_path, monkeypatch)
    assert docker.prunes == []


async def test_a_failed_prune_never_fails_the_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    docker = FakeDocker(ROOTLESS, prune_code=1)
    await _load(docker, tmp_path, monkeypatch)
    assert docker.prunes  # tried
