"""
`fact-harness` and `fact-check` on a `docker` runner: installed once per factory SHA in a volume, read-only, offline.

Docker is faked at `docker_cli.docker`: the fake fills a volume when `uv tool install` runs in it, and the harness
starts from a volume only once that happened.
"""

from collections.abc import Sequence
from pathlib import Path

import pytest
from fact.core.factory_sha import UNKNOWN
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.worker.runners import docker_cli, sandbox_harness
from fact.worker.runners.docker_run_args import run_args

SHA = "c" * 40
VOLUME = f"fact-tools-harness-{SHA}"
IMAGE = "fact-sandbox/fact-stock/stock:abc"


class FakeDocker:
    """The `docker` CLI's calls, and the volumes `uv tool install` filled."""

    def __init__(self, *, install_fails: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.filled: set[str] = set()
        self.install_fails = install_fails

    @staticmethod
    def _volume(args: Sequence[str]) -> str:
        mount = args[args.index("--mount") + 1]
        return mount.split("source=")[1].split(",")[0]

    async def __call__(self, args: Sequence[str], _timeout: float = 0) -> tuple[int, list[str]]:
        args = list(args)
        self.calls.append(args)
        if args[0] == "run" and str(sandbox_harness.EXECUTABLE) in args:  # the offline check
            return (0 if self._volume(args) in self.filled else 1), []
        if args[0] == "run" and args[args.index("--entrypoint") + 1] == "uv":
            if self.install_fails:
                return 1, ["error: failed to fetch git+https://github.com/Kahncode/fact"]
            self.filled.add(self._volume(args))
        return 0, []

    def installs(self) -> list[list[str]]:
        return [c for c in self.calls if c[0] == "run" and "uv" in c and "tool" in c]


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    fake = FakeDocker()
    monkeypatch.setattr(docker_cli, "docker", fake)
    return fake


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path)


def test_the_run_container_mounts_the_harness_volume_read_only() -> None:
    pool = RunnerPool(pool="acme/docker")
    args = run_args("r1", IMAGE, pool, [], harness_volume=VOLUME)

    mounts = [args[i + 1] for i, a in enumerate(args) if a == "--mount"]
    assert f"type=volume,source={VOLUME},target=/opt/fact-runner/harness,readonly" in mounts


async def test_the_first_run_installs_the_harness_and_the_next_one_starts_it_offline(
    settings: Settings, docker: FakeDocker
) -> None:
    assert await sandbox_harness.ensure_volume(settings, IMAGE, SHA) == VOLUME
    harness, sdk = docker.installs()  # fact-check and fact-scaffold beside the harness, at the same SHA
    assert f"fact-harness @ git+https://github.com/Kahncode/fact@{SHA}#subdirectory=harness" in harness
    assert f"fact-sdk @ git+https://github.com/Kahncode/fact@{SHA}#subdirectory=sdk" in sdk
    assert f"UV_PYTHON_INSTALL_DIR={sandbox_harness.HARNESS}/python" in harness  # its Python is in the volume too
    docker.calls.clear()

    assert await sandbox_harness.ensure_volume(settings, IMAGE, SHA) == VOLUME  # the next run, same factory SHA

    (check,) = docker.calls  # nothing installed: one start of the volume's harness, with no network
    assert check[check.index("--network") + 1] == "none"
    assert f"type=volume,source={VOLUME},target={sandbox_harness.HARNESS},readonly" in check
    assert check[-2:] == ["/opt/fact-runner/harness/bin/fact-harness", "/opt/fact-runner/harness/bin/fact-check"]


async def test_a_fill_that_fails_mounts_no_harness_and_is_not_tried_again(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    docker = FakeDocker(install_fails=True)
    monkeypatch.setattr(docker_cli, "docker", docker)

    assert await sandbox_harness.ensure_volume(settings, IMAGE, SHA) is None  # the agent step runs uvx, as before
    docker.calls.clear()

    assert await sandbox_harness.ensure_volume(settings, IMAGE, SHA) is None  # the next prepare, or Resume planning
    assert docker.calls == []  # no new fill, no container: the container is made at once


async def test_a_source_tree_without_a_sha_installs_nothing(settings: Settings, docker: FakeDocker) -> None:
    assert await sandbox_harness.ensure_volume(settings, IMAGE, UNKNOWN) is None
    assert docker.calls == []


async def test_the_agent_step_runs_it_only_from_a_read_only_mount_of_its_sha(monkeypatch: pytest.MonkeyPatch) -> None:
    async def inspect(args: Sequence[str], _timeout: float = 0) -> tuple[int, list[str]]:  # noqa: ARG001
        return 0, ["fact-ws-r1\t/workspace\ttrue", f"{VOLUME}\t/opt/fact-runner/harness\tfalse", ""]

    monkeypatch.setattr(docker_cli, "docker", inspect)

    assert await sandbox_harness.mounted("fact-run-r1", SHA)
    assert not await sandbox_harness.mounted("fact-run-r1", "d" * 40)  # another factory version's: uvx
