"""A light workspace on DockerRunner: the cache volume read-only in the sandbox, filled by fact's own container."""

import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog
from docker_env import BASE_IMAGE, needs_docker
from fact.core.factory_sha import UNKNOWN
from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import repos_volume
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.runners import DockerRunner, ExecExit, ExecLine, docker_cache, docker_clones
from fact.worker.runners.docker_cli import cache_container, container_name, volume_name
from fact.worker.runners.repo_cache import CachedCheckout, Git
from filelock import Timeout

FULL_NAME = "acme/widget"
BRANCH = "fact/plan-1"
CACHE = "/repos/acme.widget.git"
DOCKERFILE = f"""FROM {BASE_IMAGE}
RUN apk add --no-cache git git-lfs && adduser -D -u 1000 fact \\
    && mkdir /workspace /repos && chown fact:fact /workspace /repos
COPY --chown=fact:fact remote.git /srv/remote.git
"""

pytestmark = [needs_docker, pytest.mark.timeout(300)]  # the first test builds the image


def _run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    result = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=check)  # noqa: S603
    return result.stdout.strip()


@pytest.fixture(scope="module")
def image(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Build the test image: `main` with README.md in /srv/remote.git, standing in for GitHub."""
    context = tmp_path_factory.mktemp("image")
    seed = context / "seed"
    _run("git", "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _run("git", "add", ".", cwd=seed)
    _run("git", "-c", "user.name=seed", "-c", "user.email=seed@example.com", "commit", "-m", "init", cwd=seed)
    _run("git", "clone", "--bare", str(seed), str(context / "remote.git"))
    (context / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
    tag = f"fact-test/docker-repo-cache:{uuid.uuid4().hex[:12]}"
    _run("docker", "build", "--quiet", "--tag", tag, str(context))
    yield tag
    _run("docker", "image", "rm", "--force", tag, check=False)


@pytest.fixture
def pool() -> Iterator[RunnerPool]:
    """Make a pool of its own, keyed as runners hold it (`<project>/<pool>`), so the test's cache volume is its own; remove that volume afterwards."""
    pool = RunnerPool(pool=f"proj/t{uuid.uuid4().hex[:8]}", memory="512m", cpus=1, pids=256)
    yield pool
    _run("docker", "volume", "rm", "--force", repos_volume(pool.name, [FULL_NAME]), check=False)


@pytest.fixture
def run_id() -> Iterator[str]:
    run = f"t-{uuid.uuid4().hex[:12]}"
    yield run
    _run("docker", "rm", "--force", container_name(run), cache_container(run), check=False)
    _run("docker", "volume", "rm", "--force", volume_name(run), check=False)


@pytest.fixture
def runner(settings: Settings, image: str, pool: RunnerPool) -> DockerRunner:
    return DockerRunner(
        settings, {"tiny": image}, pool, remote_url=lambda _name: "file:///srv/remote.git", harness_sha=UNKNOWN
    )


def _spec(run_id: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH)
    return WorkspaceSpec(run_id=run_id, task_key="fact:acme/plan-1", repos=[repo], light=True, sandbox="tiny")


async def _exit(runner: DockerRunner, handle: WorkspaceHandle, script: str) -> tuple[int, str]:
    items = [item async for item in runner.exec(handle, ["sh", "-c", script], cwd="widget")]
    assert isinstance(items[-1], ExecExit)
    return items[-1].exit_code, "\n".join(i.text for i in items if isinstance(i, ExecLine))


async def test_the_sandbox_cannot_write_the_cache_and_its_own_clone_commits_and_pushes(
    runner: DockerRunner, run_id: str
) -> None:
    handle = await runner.prepare(_spec(run_id))

    for planted in (
        f"touch /repos/planted {CACHE}/planted",
        f"printf '#!/bin/sh\\n' > {CACHE}/hooks/reference-transaction",
        f"git --git-dir {CACHE} config remote.origin.url file:///elsewhere.git",
    ):
        code, out = await _exit(runner, handle, planted)
        assert code != 0, (planted, out)
    mounts = _run(
        "docker", "inspect", "--format", "{{range .Mounts}}{{.Destination}}={{.RW}} {{end}}", container_name(run_id)
    )
    assert "/repos=false" in mounts.split()
    assert not _run("docker", "ps", "--all", "--quiet", "--filter", f"name={cache_container(run_id)}")

    code, out = await _exit(runner, handle, "echo plan > spec.md && git add spec.md && git commit -qm plan")
    assert code == 0, out
    code, out = await _exit(runner, handle, f"git push --quiet origin HEAD:{BRANCH} && git rev-parse HEAD")
    assert code == 0, out
    pushed = await _exit(runner, handle, f"git -C /srv/remote.git rev-parse refs/heads/{BRANCH}")
    assert pushed == (0, out.splitlines()[-1])


async def test_a_second_run_finds_the_cache_fact_filled(runner: DockerRunner, run_id: str) -> None:
    with structlog.testing.capture_logs() as logs:
        first = await runner.prepare(_spec(run_id))
        await runner.teardown(first)
        second_id = f"{run_id}-2"
        try:
            second = await runner.prepare(_spec(second_id))
            code, out = await _exit(runner, second, "git log -1 --format=%s origin/main; cat README.md")
        finally:
            _run("docker", "rm", "--force", container_name(second_id), cache_container(second_id), check=False)
            _run("docker", "volume", "rm", "--force", volume_name(second_id), check=False)

    assert (code, out.splitlines()) == (0, ["init", "hello"])
    # the task branch is on nobody's remote: git's "no" is an answer, not a failed command
    assert not [e for e in logs if e["event"] == "container_command_failed"]


async def test_the_clone_in_the_sandbox_runs_holding_the_cache_volume_s_lock(
    runner: DockerRunner, run_id: str, settings: Settings, pool: RunnerPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = docker_cache.lock(settings.workspaces_dir, repos_volume(pool.name, [FULL_NAME]))
    real_clone = docker_clones.clone
    held: list[bool] = []

    async def clone(git: Git, checkout: CachedCheckout, identity: tuple[str, str]) -> bool:
        try:
            await lock.acquire(timeout=0)
        except Timeout:
            held.append(True)
        else:
            await lock.release()
            held.append(False)
        return await real_clone(git, checkout, identity)

    monkeypatch.setattr(docker_clones, "clone", clone)
    await runner.prepare(_spec(run_id))

    assert held == [True]  # no refresh of the volume can reset the cache while the clone reads it
