"""DockerRunner against real Docker: a tiny image with a bare repository inside standing in for GitHub."""

# ruff: noqa: F811 - the tests take the fixtures imported from docker_runner_fixtures by name
import pytest
import structlog
from docker_env import needs_docker
from docker_runner_fixtures import (  # noqa: F401 - fixtures
    FULL_NAME,
    RESUMED,
    TOKEN,
    FakeApp,
    _collect,
    _out,
    _run,
    _spec,
    fake_app,
    image,
    run_id,
    runner,
)
from exec_stop import collect_stopping_after
from fact.core.runner_settings import RunnerPool
from fact.worker.runners import DockerRunner, ExecExit
from fact.worker.runners.docker_cli import container_name, volume_name
from fact.worker.runners.docker_run_args import run_args

pytestmark = [needs_docker, pytest.mark.timeout(300)]  # the first test builds the image


def test_run_args_order_and_no_host_mount() -> None:
    pool = RunnerPool(pool="acme/docker", run_args=["--pool-arg"])
    args = run_args("r1", "img:tag", pool, ["--shm-size=1g"])

    assert args[2:6] == ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    assert args.index("--pids-limit") < args.index("--pool-arg") < args.index("--shm-size=1g") < args.index("img:tag")
    assert "-v" not in args
    assert "--volume" not in args
    mounts = [args[i + 1] for i, a in enumerate(args) if a == "--mount"]
    assert mounts == ["type=volume,source=fact-ws-r1,target=/workspace"]
    light = run_args("r1", "img:tag", pool, [], "fact-repos-docker-abc")
    assert [light[i + 1] for i, a in enumerate(light) if a == "--mount"][1:] == [
        "type=volume,source=fact-repos-docker-abc,target=/repos,readonly"  # only fact's cache container writes it
    ]


async def test_prepare_exec_teardown(runner: DockerRunner, run_id: str, fake_app: FakeApp) -> None:
    with structlog.testing.capture_logs() as logs:
        handle = await runner.prepare(_spec(run_id))
        prepare_tokens = len(fake_app.asked)
        out = await _out(
            runner, handle, "sh", "-c", 'pwd; cat README.md; git branch --show-current; echo "$GITHUB_TOKEN"'
        )
        config = await _out(runner, handle, "sh", "-c", "cat .git/config ~/.gitconfig; git config user.name")
        workspace_md = await _out(runner, handle, "cat", "/workspace/WORKSPACE.md")

    assert handle.repos == {FULL_NAME: "/workspace/widget"}
    assert handle.container_start_ms is not None  # an interactive turn's timings take it
    assert out.splitlines() == ["/workspace/widget", "hello", "fact/task-146", TOKEN]
    assert fake_app.asked[-1] == (run_id, [FULL_NAME], "read")
    # one each for the clone and the LFS-smudging checkout, not one for all of prepare
    assert fake_app.asked[:prepare_tokens] == [(run_id, [FULL_NAME], "read")] * len(["clone", "checkout"])
    assert "fact/task-146" in workspace_md
    assert "fact[bot]" in config
    assert not [e for e in logs if e["event"] == "container_command_failed"]  # the new branch is no failure
    assert any(e["event"] == "workspace_ready" for e in logs)
    inspect = _run("docker", "inspect", container_name(run_id))
    for where in (config, inspect, str(logs)):
        assert TOKEN not in where

    await runner.teardown(handle)
    await runner.teardown(handle)
    assert not _run("docker", "ps", "--all", "--quiet", "--filter", f"name={container_name(run_id)}")
    assert not _run("docker", "volume", "ls", "--quiet", "--filter", f"name={volume_name(run_id)}")


async def test_timeout_kills_the_command_inside(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))

    _, end = await _collect(runner.exec(handle, ["sh", "-c", "sleep 300 & sleep 301"], timeout=1))

    assert end == ExecExit(exit_code=-1, timed_out=True)
    top = _run("docker", "top", container_name(run_id))
    assert "sleep 30" not in top


async def test_with_a_grace_the_command_inside_is_asked_to_stop(
    runner: DockerRunner, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    handle = await runner.prepare(_spec(run_id))
    # the loop starts no process: the signal goes to the whole group, and `sh` prints `Terminated` for a child it kills
    script = "trap 'echo stopping; exit 0' TERM; echo started; while :; do :; done"

    stream = runner.exec(handle, ["sh", "-c", script], timeout=0.001, grace=30)
    lines, end = await collect_stopping_after(monkeypatch, "started", stream)

    assert (lines, end.timed_out) == (["started", "stopping"], True)


async def test_background_children_die_with_their_command(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))

    _, end = await _collect(runner.exec(handle, ["sh", "-c", "sleep 302 &"]))

    assert end == ExecExit(exit_code=0, timed_out=False)
    assert "sleep 302" not in _run("docker", "top", container_name(run_id))


async def test_exec_starts_a_stopped_container(runner: DockerRunner, run_id: str) -> None:
    handle = await runner.prepare(_spec(run_id))
    _run("docker", "stop", "--time", "1", container_name(run_id))

    assert await _out(runner, handle, "cat", "README.md") == "hello"


async def test_prepare_reuses_a_finished_workspace_and_redoes_a_half_made_one(
    runner: DockerRunner, run_id: str
) -> None:
    handle = await runner.prepare(_spec(run_id, RESUMED))
    assert await _out(runner, handle, "cat", "work.txt") == "in progress"  # resumed from origin/<branch>
    await _out(runner, handle, "touch", "marker")

    again = await runner.prepare(_spec(run_id, RESUMED))
    assert again == handle.model_copy(update={"container_start_ms": None})  # no container started this time
    await _out(runner, handle, "test", "-f", "marker")  # not cloned again

    await _out(runner, handle, "rm", "/workspace/WORKSPACE.md")  # as if an attempt died before finishing
    await runner.prepare(_spec(run_id, RESUMED))
    lines, end = await _collect(runner.exec(handle, ["test", "-f", "marker"], cwd="widget"))
    assert end.exit_code == 1, lines
