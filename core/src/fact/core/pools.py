"""
Runner pools: factory resources (`pools` in `fact.yaml`, `Settings.pools`) that projects name in `runner_pool`.

A pool is configuration, not a process: where runs execute and how many runs of the projects naming it go at once.
Its runners poll `runner-<name>` (`fact.core.activity_contract.runner_queue`). Its `blocks` name the pools it makes
unavailable while it is paused (`fact.core.pool_pause`): pools whose runners use the same Claude subscription.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_POOL = "local"  # the pool a project naming none runs on, and the only one when `fact.yaml` defines none
POOL_NAME = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"  # it names the runner queue `runner-<pool>`
PoolType = Literal["local", "docker"]  # where its runs execute: on this machine, or each in its own container
DOCKER_ONLY_FIELDS = frozenset({"memory", "cpus", "pids", "run_args"})


class RunnerPoolSettings(BaseModel):
    """
    A runner pool: where runs execute, and how many of its projects' runs go at once (the only concurrency cap).

    `local` runs on this machine; `docker` runs each in its own container, with the resource limits and extra
    `docker run` arguments below. Those fields mean nothing on `local`, so setting one there is refused.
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

    @model_validator(mode="after")
    def _docker_fields_only_on_docker(self) -> Self:
        if self.type != "docker" and (misplaced := sorted(DOCKER_ONLY_FIELDS & self.model_fields_set)):
            msg = f"{', '.join(misplaced)}: only for type docker, not {self.type}"
            raise ValueError(msg)
        return self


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
