"""A run's `docker run` takes the limits and `run_args` of the runner's own entry for the pool, never the project's."""

from fact.core.pools import RunnerPoolSettings
from fact.core.runner_settings import RunnerPool
from fact.worker.runners.docker_cli import cache_run_args, run_args

# what the project declares: the runner with an entry for the pool never applies it
DECLARED = RunnerPoolSettings(name="docker", type="docker", memory="64g", run_args=["--privileged"])


def _flag(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_docker_run_takes_the_entry_s_limits_and_run_args() -> None:
    entry = RunnerPool(pool="acme/docker", memory="2g", cpus=1.5, pids=64, run_args=["--network=none"])
    pool = entry.run_as(DECLARED)

    for args in (run_args("r1", "img:tag", pool, ["--workflow-arg"]), cache_run_args("r1", "img:tag", pool, "repos")):
        assert (_flag(args, "--memory"), _flag(args, "--cpus"), _flag(args, "--pids-limit")) == ("2g", "1.5", "64")
        assert "--network=none" in args
        assert "--privileged" not in args
    args = run_args("r1", "img:tag", pool, ["--workflow-arg"])
    assert args.index("--pids-limit") < args.index("--network=none") < args.index("--workflow-arg")


def test_an_entry_without_limits_runs_with_fact_s_defaults() -> None:
    args = run_args("r1", "img:tag", RunnerPool(pool="acme/docker").run_as(DECLARED), [])

    assert (_flag(args, "--memory"), _flag(args, "--cpus"), _flag(args, "--pids-limit")) == ("8g", "4", "4096")
    assert "--privileged" not in args
