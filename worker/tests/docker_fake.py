"""The `docker` CLI faked for the docker runner's chats: containers, their session folders and the commands run in them."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import pytest
from fact.core.light_sandbox import END_SESSION, LABEL_LIGHT
from fact.core.sandboxes import repos_volume
from fact.core.types import WorkspaceSpec
from fact.worker.runners import docker_cache, docker_cli, docker_clones, docker_exec, sandbox_harness, sandbox_tools
from fact.worker.runners.base import ExecExit, ExecLine, ExecOutput
from fact.worker.runners.docker_exec import ExecOptions
from fact.worker.runners.sandbox_git import FACT_GIT

BRANCH = "fact/plan-1"


@dataclass
class Container:
    label: str
    state: str = "running"
    folders: set[str] = field(default_factory=set)  # session folders, by path
    written: set[str] = field(default_factory=set)  # files written by fact, by path
    remote: set[str] = field(default_factory=set)  # the branches its repository's remote has, as `origin/<branch>`
    checkouts: list[str] = field(default_factory=list)  # what each checkout started from, in order


def git_args(argv: Sequence[str]) -> list[str]:
    """Return the git arguments of a command fact's own `FACT_GIT.argv` built, without its environment, config and `git`; else []."""
    if argv[: len(FACT_GIT.command)] != list(FACT_GIT.command):
        return []
    return list(argv[len(FACT_GIT.command) + 2 * len(FACT_GIT.config) :])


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

    async def exec_stream(
        self,
        container: str,
        argv: Sequence[str],
        workdir: PurePosixPath,
        env: Mapping[str, str],  # noqa: ARG002
        options: ExecOptions,  # noqa: ARG002
    ) -> AsyncIterator[ExecOutput]:
        self.execs.append(Exec(container, list(argv), workdir))
        code, out = self._run(self.containers[container], container, list(argv))
        for line in out:
            yield ExecLine(line)
        yield ExecExit(code)

    def _run(self, found: Container, container: str, argv: list[str]) -> tuple[int, list[str]]:
        script = argv[2] if argv[:2] == [docker_cli.SH, "-c"] else ""
        git = git_args(argv)  # fact's own git: its arguments alone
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
        elif git[:2] == ["rev-parse", "--verify"]:  # a branch on the remote: git's answer to "is there one"
            return (0, ["c0ffee"]) if git[-1] in found.remote else (1, [])
        elif git[:1] == ["checkout"]:
            found.checkouts.append(git[-1])
        return 0, []

    def folders(self, container: str) -> set[str]:
        return set(self.containers[container].folders)


def fake_docker(monkeypatch: pytest.MonkeyPatch, fake: FakeDocker | None = None) -> FakeDocker:
    """Fake the docker runner's command layer, and what a light prepare does beside it (the cache, the volumes)."""
    fake = fake or FakeDocker()
    monkeypatch.setattr(docker_cli, "docker", fake.docker)
    monkeypatch.setattr(docker_exec, "exec_stream", fake.exec_stream)

    async def refresh(spec: WorkspaceSpec, image: str, pool: object, *_args: object, **_kw: object) -> str:  # noqa: ARG001
        names = [repo.full_name for repo in spec.repos]
        return repos_volume(pool.name, names)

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
