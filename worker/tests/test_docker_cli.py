"""A run's `docker run` takes the limits and `run_args` of the runner's own entry for the pool: a project sets none."""

from collections.abc import Callable

import pytest
from fact.core.machine_docker import limits_help
from fact.core.runner_settings import RunnerPool
from fact.core.sandboxes import container_name
from fact.worker.runners import docker_cli
from fact.worker.runners.base import RunnerError
from fact.worker.runners.docker_run_args import cache_run_args, light_run_args, run_args


def _flag(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_docker_run_takes_the_entry_s_limits_and_run_args() -> None:
    pool = RunnerPool(pool="acme/docker", memory="2g", cpus=1.5, pids=64, run_args=["--network=none"])

    for args in (run_args("r1", "img:tag", pool, ["--shm-size=1g"]), cache_run_args("r1", "img:tag", pool, "repos")):
        assert (_flag(args, "--memory"), _flag(args, "--cpus"), _flag(args, "--pids-limit")) == ("2g", "1.5", "64")
        assert "--network=none" in args
    args = run_args("r1", "img:tag", pool, ["--shm-size=1g"])
    assert args.index("--pids-limit") < args.index("--network=none") < args.index("--shm-size=1g")


def test_an_entry_without_limits_runs_with_fact_s_defaults() -> None:
    args = run_args("r1", "img:tag", RunnerPool(pool="acme/docker"), [])

    assert (_flag(args, "--memory"), _flag(args, "--cpus"), _flag(args, "--pids-limit")) == ("8g", "4", "4096")


@pytest.mark.parametrize("build", [run_args, light_run_args])
def test_no_container_starts_with_a_refused_workflow_argument(build: Callable[..., list[str]]) -> None:
    pool = RunnerPool(pool="acme/docker")

    with pytest.raises(RunnerError, match="--privileged"):
        build("r1", "img:tag", pool, ["--privileged"], "repos")
    allowed = RunnerPool(pool="acme/docker", allow_unsafe_sandbox_args=True)
    assert "--privileged" in build("r1", "img:tag", allowed, ["--privileged"], "repos")


NO_CPU = (
    "docker: Error response from daemon: NanoCPUs can not be set, as your kernel does not support CPU CFS scheduler "
    "or the cgroup is not mounted"
)
NO_MEMORY = (
    "WARNING: Your kernel does not support memory limit capabilities or the cgroup is not mounted. "
    "Limitation discarded."
)
NO_SWAP = (
    "WARNING: Your kernel does not support swap limit capabilities or the cgroup is not mounted. "
    "Memory limited without swap."
)


@pytest.mark.parametrize(
    ("code", "line", "error", "names_commands"),
    [
        (125, NO_CPU, "NanoCPUs", True),
        (0, NO_MEMORY, "memory limit", True),  # Docker started it without the limit
        (125, f"{NO_SWAP}\nConflict. The container name is in use", "Conflict", False),
        (0, NO_SWAP, None, False),
    ],
)
async def test_no_container_runs_without_its_limits(
    monkeypatch: pytest.MonkeyPatch, code: int, line: str, error: str | None, *, names_commands: bool
) -> None:
    calls: list[list[str]] = []

    async def docker(args: list[str], timeout: float = 0.0) -> tuple[int, list[str]]:  # noqa: ARG001, ASYNC109
        calls.append(args)
        return (code, line.splitlines()) if args[0] == "run" else (0, [])

    monkeypatch.setattr(docker_cli, "docker", docker)
    monkeypatch.setattr(docker_cli.sys, "platform", "linux")
    args = run_args("r1", "img:tag", RunnerPool(pool="acme/docker"), [])

    if error is None:
        await docker_cli.docker_run(args)
        return
    with pytest.raises(RunnerError, match=error) as failed:
        await docker_cli.docker_run(args)
    assert (limits_help() in str(failed.value)) is names_commands
    assert (["rm", "--force", container_name("r1")] in calls) is (code == 0)
