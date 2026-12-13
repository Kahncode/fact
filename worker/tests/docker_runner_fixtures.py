"""The fixtures the DockerRunner tests share: a tiny image with a bare repository inside standing in for GitHub."""

import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from docker_env import BASE_IMAGE
from fact.core.factory_sha import UNKNOWN
from fact.core.github.run_access import Access
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.runners import DockerRunner, ExecExit, ExecLine
from fact.worker.runners.docker_cli import container_name, volume_name

FULL_NAME = "acme/widget"
RESUMED = "fact/task-resumed"
TOKEN = "ghs_fake_read_token_4f2a"  # noqa: S105 - a fake, looked for where it must never be
DOCKERFILE = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs && adduser -D -u 1000 fact && mkdir /workspace && chown fact:fact /workspace
COPY --chown=fact:fact remote.git /srv/remote.git
ENV PATH=/home/fact/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
"""


def _run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)  # noqa: S603
    return result.stdout.strip()


def _git(*args: str, cwd: Path) -> None:
    _run("git", "-c", "user.name=seed", "-c", "user.email=seed@example.com", *args, cwd=cwd)


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build the test image: `main` with README.md, and `fact/task-resumed` with work.txt, in /srv/remote.git."""
    context = tmp_path_factory.mktemp("image")
    seed = context / "seed"
    _run("git", "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "init", cwd=seed)
    _git("checkout", "-b", RESUMED, cwd=seed)
    (seed / "work.txt").write_text("in progress\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "wip", cwd=seed)
    _run("git", "clone", "--bare", str(seed), str(context / "remote.git"))
    (context / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    tag = f"fact-test/docker-runner:{uuid.uuid4().hex[:12]}"
    _run("docker", "build", "--quiet", "--tag", tag, str(context))
    yield tag
    _run("docker", "image", "rm", "--force", tag, check=False)


class FakeApp:
    """The runner's GitHub (`RunGitHub`), with the run, repositories and access it asked for recorded."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, list[str], Access]] = []

    async def token(self, run_id: str, repositories: list[str], access: Access) -> str:
        self.asked.append((run_id, list(repositories), access))
        return TOKEN

    async def identity(self) -> tuple[str, str]:
        return "fact[bot]", "1+fact[bot]@users.noreply.github.com"

    def held(self) -> dict[str, str]:
        return {"GitHub token": TOKEN}

    def held_tokens(self, run_id: str) -> list[str]:
        return [TOKEN] if (run_id, "read") in {(run, access) for run, _, access in self.asked} else []

    async def revoke(self, token: str) -> None:
        pass


@pytest.fixture
def fake_app() -> FakeApp:
    return FakeApp()


@pytest.fixture
def run_id() -> Iterator[str]:
    run = f"t-{uuid.uuid4().hex[:12]}"
    yield run
    _run("docker", "rm", "--force", container_name(run), check=False)
    _run("docker", "volume", "rm", "--force", volume_name(run), check=False)


@pytest.fixture
def runner(settings: Settings, image: str, fake_app: FakeApp) -> DockerRunner:
    pool = RunnerPool(pool="acme/docker", memory="512m", cpus=1, pids=256)
    return DockerRunner(
        settings,
        {"tiny": image},
        pool,
        remote_url=lambda _name: "file:///srv/remote.git",
        github=fake_app,
        harness_sha=UNKNOWN,  # installs no harness: these tests never run one
    )


def _spec(run_id: str, branch: str = "fact/task-146") -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=branch, role="library")
    return WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#146", repos=[repo], sandbox="tiny")


async def _collect(stream: AsyncIterator[ExecLine | ExecExit]) -> tuple[list[str], ExecExit]:
    items = [i async for i in stream]
    assert isinstance(items[-1], ExecExit)
    return [i.text for i in items if isinstance(i, ExecLine)], items[-1]


async def _out(runner: DockerRunner, handle: WorkspaceHandle, *argv: str) -> str:
    lines, end = await _collect(runner.exec(handle, list(argv), cwd="widget"))
    assert end.exit_code == 0, lines
    return "\n".join(lines)
