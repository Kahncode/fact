"""A run's `docker run` takes the limits and `run_args` of the runner's own entry for the pool: a project sets none."""

from collections.abc import Callable

import pytest
from fact.core.runner_settings import RunnerPool
from fact.worker.runners.base import RunnerError
from fact.worker.runners.docker_cli import cache_run_args, light_run_args, run_args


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
