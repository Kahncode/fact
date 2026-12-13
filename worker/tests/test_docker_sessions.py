"""A chat on DockerRunner: a session folder in its pool's shared light container, deleted at its end (Docker faked)."""

from pathlib import PurePosixPath

import pytest
from docker_fake import BRANCH, FakeDocker, fake_docker
from fact.core.factory_sha import UNKNOWN
from fact.core.light_sandbox import LIGHT_PREFIX
from fact.core.runner_settings import RunnerPool
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import DockerRunner, RunnerError, docker_light

IDLE_S = 30 * 60.0


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> FakeDocker:
    return fake_docker(monkeypatch)


@pytest.fixture
def clock() -> Clock:
    return Clock()


def _runner(settings: Settings, pool: str, clock: Clock) -> DockerRunner:
    entry = RunnerPool(pool=pool)
    return DockerRunner(settings, {"light": "fact-sandbox/fact-stock/light:1"}, entry, harness_sha=UNKNOWN, clock=clock)


def _spec(run_id: str, full_name: str = "acme/widget") -> WorkspaceSpec:
    repo = RepoCheckout(full_name=full_name, default_branch="main", branch=BRANCH)
    return WorkspaceSpec(
        run_id=run_id, task_key="fact:acme/plan-1", repos=[repo], sandbox="light", light=True, chat=True, shallow=True
    )


async def _exec(runner: DockerRunner, handle: object, cwd: str) -> None:
    async for _ in runner.exec(handle, ["git", "status"], cwd=cwd):  # type: ignore[arg-type]
        pass


async def test_two_chats_of_one_project_run_in_one_container_each_in_its_own_folder(
    settings: Settings, docker: FakeDocker, clock: Clock
) -> None:
    runner = _runner(settings, "acme/docker", clock)

    first = await runner.prepare(_spec("run-a"))
    second = await runner.prepare(_spec("run-b"))
    await _exec(runner, first, "widget")

    (made,) = docker.made
    assert first.container == second.container == made
    assert made.startswith(f"{LIGHT_PREFIX}acme.docker-")
    assert (first.root, second.root) == ("/workspace/run-a", "/workspace/run-b")
    assert first.repos == {"acme/widget": "/workspace/run-a/widget"}
    assert docker.folders(made) == {"/workspace/run-a", "/workspace/run-b"}
    assert (docker.execs[-1].container, docker.execs[-1].workdir) == (made, PurePosixPath("/workspace/run-a/widget"))
    with pytest.raises(RunnerError, match="outside the workspace"):
        await _exec(runner, first, "../run-b/widget")  # a session's commands stay in its folder


async def test_chats_of_two_projects_never_share_a_container(
    settings: Settings, docker: FakeDocker, clock: Clock
) -> None:
    acme = await _runner(settings, "acme/docker", clock).prepare(_spec("run-a"))
    beta = await _runner(settings, "beta/docker", clock).prepare(_spec("run-b", "beta/widget"))

    assert acme.container != beta.container
    assert sorted(docker.made) == sorted([acme.container, beta.container])
    with pytest.raises(RunnerError, match="not a shared light container of pool acme/docker"):
        await _exec(_runner(settings, "acme/docker", clock), beta, "widget")


async def test_a_chat_s_end_ends_its_processes_and_deletes_its_folder_only(
    settings: Settings, docker: FakeDocker, clock: Clock
) -> None:
    runner = _runner(settings, "acme/docker", clock)
    ending, staying = await runner.prepare(_spec("run-a")), await runner.prepare(_spec("run-b"))
    container = ending.container or ""
    docker.live[(container, "/workspace/run-a")] = ["41", "42"]  # its relay and its `claude`

    await runner.teardown(ending)
    await runner.teardown(ending)  # safe twice

    assert docker.folders(container) == {staying.root}
    assert docker.live == {}
    assert docker.containers[container].state == "running"  # the shared container stays for the other session


async def test_the_shared_container_stops_once_no_session_used_it_for_idle_stop(
    settings: Settings, docker: FakeDocker, clock: Clock
) -> None:
    runner = _runner(settings, "acme/docker", clock)
    handle = await runner.prepare(_spec("run-a"))
    container, locks = handle.container or "", settings.workspaces_dir

    clock.now += IDLE_S * 2  # a session holds it however long it lasts
    assert await docker_light.stop_idle(locks, ["acme/docker"], IDLE_S, clock.now) == []
    await runner.teardown(handle)
    clock.now += IDLE_S - 1
    assert await docker_light.stop_idle(locks, ["acme/docker"], IDLE_S, clock.now) == []
    clock.now += 1
    assert await docker_light.stop_idle(locks, ["acme/docker"], IDLE_S, clock.now) == [container]
    assert docker.containers[container].state == "exited"

    again = await runner.prepare(_spec("run-b"))  # the next session starts it again
    assert (again.container, docker.containers[container].state, docker.made) == (container, "running", [container])
