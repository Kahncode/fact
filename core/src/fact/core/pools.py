"""
Runner pools: factory resources (`pools` in `fact.yaml`, `Settings.pools`) that projects name in `runner_pool`.

A pool is configuration, not a process: where runs execute and how many runs of the projects naming it go at once.
Its runners poll `runner-<name>` (`fact.core.activity_contract.runner_queue`). Its `blocks` name the pools it makes
unavailable while it is paused (`fact.core.pool_pause`): pools whose runners use the same Claude subscription.

A `github` pool has no runners of its own: each run dispatches the project's runner workflow
(`.github/workflows/<workflow>` on its home's default branch), one GitHub Actions job per run, which polls only that
run's queue (`fact.core.activity_contract.github_runner_queue`) and runs its container as a `docker` pool does.
"""

from datetime import timedelta
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_POOL = "local"  # the pool a project naming none runs on, and the only one when `fact.yaml` defines none
POOL_NAME = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"  # it names the runner queue `runner-<pool>`
PoolType = Literal["local", "docker", "github"]  # where its runs execute: this machine, a container, or a GitHub job
DOCKER_ONLY_FIELDS = frozenset({"memory", "cpus", "pids", "run_args"})  # the run's container: `docker`, `github`
CONTAINER_POOLS = frozenset({"docker", "github"})  # the pools that run each run in its own container
RUNNER_POOLS = frozenset(
    {"local", "docker"}
)  # the pools whose runners poll `runner-<pool>` (a `github` one's job: its run's)
GITHUB_POOL = "github"  # a pool whose runs each dispatch a GitHub Actions job, the run's only runner
RUNNER_WORKFLOW = "fact-runner.yaml"  # the runner workflow a `github` pool dispatches, under `.github/workflows/`
GITHUB_JOB_LIMIT = timedelta(hours=6)  # GitHub's limit on a hosted runner's job: GitHub kills the job past it
JOB_DEADLINE_MARGIN = timedelta(minutes=30)  # a `github` pool's default: its runs start no step this close to the limit


class RunnerPoolSettings(BaseModel):
    """
    A runner pool: where runs execute, and how many of its projects' runs go at once (the only concurrency cap).

    `local` runs on this machine; `docker` runs each in its own container, with the resource limits and extra
    `docker run` arguments below. Those fields mean nothing on `local`, so setting one there is refused. `github`
    dispatches its project's runner workflow `workflow` per run; the job runs the run's container with the same limits
    and arguments. `workflow` means something only there.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=POOL_NAME)
    type: PoolType = "local"
    max_concurrent_runs: int = Field(default=2, ge=1)  # runs queued, running or waiting, of every project on it
    memory: str = Field(default="8g", pattern=r"^[0-9]+[bkmgBKMG]?$")  # `docker run --memory`
    cpus: float = Field(default=4, gt=0)
    pids: int = Field(default=4096, ge=1)  # `docker run --pids-limit`
    run_args: list[str] = []  # after fact's own `docker run` arguments, before the workflow's
    # the pools this one makes unavailable while it is paused: they run on the same subscription (checked by `Settings`)
    blocks: list[str] = []
    # `github`: the runner workflow's file name under `.github/workflows/` of each project's home
    workflow: str = Field(default=RUNNER_WORKFLOW, pattern=r"^[A-Za-z0-9_.-]+\.ya?ml$")
    # `github`: how long before the job's limit (`GITHUB_JOB_LIMIT`) its run starts no new step and ends `needs_human`
    job_deadline_margin: timedelta = Field(default=JOB_DEADLINE_MARGIN, ge=timedelta(0), lt=GITHUB_JOB_LIMIT)

    @model_validator(mode="after")
    def _container_fields_only_on_container_pools(self) -> Self:
        if self.type not in CONTAINER_POOLS and (misplaced := sorted(DOCKER_ONLY_FIELDS & self.model_fields_set)):
            msg = f"{', '.join(misplaced)}: only for type docker or github, not {self.type}"
            raise ValueError(msg)
        if self.type != GITHUB_POOL and (
            misplaced := sorted({"workflow", "job_deadline_margin"} & self.model_fields_set)
        ):
            msg = f"{', '.join(misplaced)}: only for type github, not {self.type}"
            raise ValueError(msg)
        return self

    @property
    def runner_workflow(self) -> str | None:
        """The runner workflow each run dispatches (`github`); None for a pool whose runners poll its queue."""
        return self.workflow if self.type == GITHUB_POOL else None


def check_blocks(pools: list[RunnerPoolSettings]) -> None:
    """Refuse a `blocks` entry naming the pool itself or a pool the settings do not define."""
    names = {p.name for p in pools}
    for pool in pools:
        if pool.name in pool.blocks:
            msg = f"pool {pool.name} cannot block itself"
            raise ValueError(msg)
        if unknown := sorted(set(pool.blocks) - names):
            msg = f"pool {pool.name} blocks unknown pools: {', '.join(unknown)}"
            raise ValueError(msg)
