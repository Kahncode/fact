"""The `docker` CLI faked for the docker runner's chats: containers, their session folders and the commands run in them."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import pytest
from fact.core.light_sandbox import END_SESSION, LABEL_LIGHT
from fact.core.sandboxes import repos_volume
from fact.core.types import WorkspaceSpec
from fact.worker.runners import docker_cache, docker_cli, docker_clones, sandbox_harness, sandbox_tools
from fact.worker.runners.base import ExecExit, ExecLine, ExecOutput

BRANCH = "fact/plan-1"


@dataclass
class Container:
    label: str
    state: str = "running"
    folders: set[str] = field(default_factory=set)  # session folders, by path
    written: set[str] = field(default_factory=set)  # files written by fact, by path


@dataclass(frozen=True)
class Exec:
    container: str
    argv: list[str]
    workdir: PurePosixPath


class FakeDocker:
    """Docker's containers in memory; commands in them act on their folders, the rest succeed."""

    def __init__(self) -> None:
        self.containers: dict[str, Container] = {}
        self.made: list[str] = []  # `docker run`, in order
        self.execs: list[Exec] = []
        self.live: dict[tuple[str, str], list[str]] = {}  # (container, folder) -> the pids of the session's processes

    async def docker(self, args: Sequence[str], timeout: float = 0.0) -> tuple[int, list[str]]:  # noqa: ASYNC109, ARG002
        a = list(args)
        found = self.containers.get(a[-1])
        if a[:2] == ["container", "inspect"] or a[0] == "inspect":
            if found is None:
                return 1, ["Error: No such container"]
            if "Running" in a[2]:
                return 0, [str(found.state == "running").lower()]
            return 0, [found.state if "Status" in a[3] else "c0ffee"]
        if a[0] == "run":
            self.containers[a[a.index("--name") + 1]] = Container(label=a[a.index("--label") + 1])
            self.made.append(a[a.index("--name") + 1])
        elif a[0] in {"start", "stop"} and found is not None:
            found.state = "running" if a[0] == "start" else "exited"
        elif a[0] == "ps":
            return 0, [
                f"{name}\t{c.label.removeprefix(f'{LABEL_LIGHT}=')}\t{c.state}"
                for name, c in self.containers.items()
                if c.label.startswith(f"{LABEL_LIGHT}=")
            ]
        return 0, []

    async def exec_stream(  # noqa: PLR0913 - `docker_cli.exec_stream`'s
        self,
        container: str,
        argv: Sequence[str],
        workdir: PurePosixPath,
        env: Mapping[str, str],  # noqa: ARG002
        timeout: float | None,  # noqa: ARG002, ASYNC109
        *,
        stdin: bytes | None = None,  # noqa: ARG002
        merge_stderr: bool = True,  # noqa: ARG002
    ) -> AsyncIterator[ExecOutput]:
        self.execs.append(Exec(container, list(argv), workdir))
        code, out = self._run(self.containers[container], container, list(argv))
        for line in out:
            yield ExecLine(line)
        yield ExecExit(code)

    def _run(self, found: Container, container: str, argv: list[str]) -> tuple[int, list[str]]:
        script = argv[2] if argv[:2] == [docker_cli.SH, "-c"] else ""
        if "mkdir -p" in script:  # a new session folder
            found.folders.add(argv[3])
        elif script == END_SESSION:
            found.folders.discard(argv[3])
            found.written = {w for w in found.written if not w.startswith(f"{argv[3]}/")}
            return 0, self.live.pop((container, argv[3]), [])
        elif script.startswith("ls"):
            return 0, sorted(PurePosixPath(f).name for f in found.folders)
        elif script.startswith("printf"):  # `_write`: the file `$1`
            found.written.add(argv[4])
        elif argv[0] == "test":
            return (0 if argv[2] in found.written else 1), []
        elif "--show-current" in argv:
            return 0, [BRANCH]
        return 0, []

    def folders(self, container: str) -> set[str]:
        return set(self.containers[container].folders)


def fake_docker(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    """Fake the docker runner's command layer, and what a light prepare does beside it (the cache, the volumes)."""
    fake = FakeDocker()
    monkeypatch.setattr(docker_cli, "docker", fake.docker)
    monkeypatch.setattr(docker_cli, "exec_stream", fake.exec_stream)

    async def refresh(spec: WorkspaceSpec, image: str, pool: object, *_args: object, **_kw: object) -> tuple:  # noqa: ARG001
        names = [repo.full_name for repo in spec.repos]
        return repos_volume(pool.name, names), dict.fromkeys(names, True)  # type: ignore[attr-defined]

    async def tools(*_args: object) -> str:
        return "fact-tools-betterleaks"

    async def harness(*_args: object) -> None:
        return None

    async def clone(*_args: object, **_kw: object) -> bool:
        return False

    monkeypatch.setattr(docker_cache, "refresh", refresh)
    monkeypatch.setattr(sandbox_tools, "ensure_volume", tools)
    monkeypatch.setattr(sandbox_harness, "ensure_volume", harness)
    monkeypatch.setattr(docker_clones, "clone", clone)
    return fake
