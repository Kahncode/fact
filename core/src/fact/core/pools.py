"""
Runner pools: each owned by one project, declared in its `.fact/project.yaml`, or the factory's own (`fact.yaml`).

A project declares its pools in `pools` and names the one its runs use in `runner_pool`; the factory's own pool is a
factory setting (`pools` in `fact.yaml`, `factory.runner_pool`) and serves only the factory project (`_factory`).

A pool is configuration, not a process: where runs execute and how many of its project's runs go at once. Everywhere
the factory keys a pool (its pause, capacity, heartbeats, tokens, queues) it keys it by its owner and name together,
`<project>/<pool>` (`pool_key`): no pool serves two projects, and two projects may each have a pool `docker`. A pool
keyed so (`keyed`) carries the key as its `name`. Its runners poll `runner-<project>.<pool>`
(`fact.core.activity_contract.runner_queue`, `pool_slug`). Its `blocks` name the pools of the same owner it makes
unavailable while it is paused (`fact.core.pool_pause`): pools whose runners use the same Claude subscription.

A `github` pool has no runners of its own: each run dispatches the project's runner workflow
(`.github/workflows/<workflow>` on its home's default branch), one GitHub Actions job per run, which polls only that
run's queue (`fact.core.activity_contract.github_runner_queue`) and runs its container as a `docker` pool does.
"""

from collections.abc import Iterable
from datetime import timedelta
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_POOL = "local"  # the pool a project declaring none has and runs on, and the factory's when `fact.yaml` has none
POOL_NAME = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"  # unique in its project; with it, it names the runner queue
KEY_SEPARATOR = "/"  # between a pool's owner and its name in its key, `<project>/<pool>`
SLUG_SEPARATOR = (
    "."  # the same in a queue or file name, `<project>.<pool>`: no pool name holds one, so it splits at its last
)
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
MEMORY = r"^[0-9]+[bkmgBKMG]?$"  # a container's `docker run --memory`, such as `8g`
DEFAULT_MEMORY, DEFAULT_CPUS, DEFAULT_PIDS = "8g", 4, 4096  # a `docker` run's limits unless its runner says others


class RunnerPoolSettings(BaseModel):
    """
    A runner pool: where runs execute, and how many of its project's runs go at once (the only concurrency cap).

    `local` runs on this machine; `docker` runs each in its own container, with the resource limits and extra
    `docker run` arguments below. Those fields mean nothing on `local`, so setting one there is refused. `github`
    dispatches its project's runner workflow `workflow` per run; the job runs the run's container with the same limits
    and arguments. `workflow` means something only there.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=POOL_NAME)  # unique in its project; `keyed`: its key `<project>/<pool>`
    type: PoolType = "local"
    max_concurrent_runs: int = Field(default=2, ge=1)  # its runs holding a slot, on every machine of the pool
    memory: str = Field(default=DEFAULT_MEMORY, pattern=MEMORY)  # `docker run --memory`
    cpus: float = Field(default=DEFAULT_CPUS, gt=0)
    pids: int = Field(default=DEFAULT_PIDS, ge=1)  # `docker run --pids-limit`
    run_args: list[str] = []  # after fact's own `docker run` arguments, before the workflow's
    # the pools of its owner this one makes unavailable while it is paused: they run on the same subscription (by
    # name, checked by `check_pools`; `keyed`: by key)
    blocks: list[str] = []
    # `github`: the runner workflow's file name under `.github/workflows/` of each project's home
    workflow: str = Field(default=RUNNER_WORKFLOW, pattern=r"^[A-Za-z0-9_.-]+\.ya?ml$")
    # `github`: how long before the job's limit (`GITHUB_JOB_LIMIT`) its run starts no new step and ends `needs_human`
    job_deadline_margin: timedelta = Field(default=JOB_DEADLINE_MARGIN, ge=timedelta(0), lt=GITHUB_JOB_LIMIT)

    @model_validator(mode="after")
    def _container_fields_only_on_container_pools(self) -> Self:
        if self.type not in CONTAINER_POOLS and (misplaced := self._changed(DOCKER_ONLY_FIELDS)):
            msg = f"{', '.join(misplaced)}: only for type docker or github, not {self.type}"
            raise ValueError(msg)
        if self.type != GITHUB_POOL and (misplaced := self._changed({"workflow", "job_deadline_margin"})):
            msg = f"{', '.join(misplaced)}: only for type github, not {self.type}"
            raise ValueError(msg)
        return self

    def _changed(self, fields: Iterable[str]) -> list[str]:
        """Return those of `fields` set to other than their default: a full dump (the API's answer) validates again."""
        return sorted(
            f for f in fields if getattr(self, f) != type(self).model_fields[f].get_default(call_default_factory=True)
        )

    @property
    def runner_workflow(self) -> str | None:
        """The runner workflow each run dispatches (`github`); None for a pool whose runners poll its queue."""
        return self.workflow if self.type == GITHUB_POOL else None


def check_pools(pools: list[RunnerPoolSettings]) -> None:
    """Refuse two pools of one name, and a `blocks` entry naming the pool itself or a pool its owner lacks."""
    names = [p.name for p in pools]
    if dupes := sorted({n for n in names if names.count(n) > 1}):
        msg = f"pool names must be unique: {', '.join(dupes)}"
        raise ValueError(msg)
    for pool in pools:
        if pool.name in pool.blocks:
            msg = f"pool {pool.name} cannot block itself"
            raise ValueError(msg)
        if foreign := sorted(b for b in pool.blocks if KEY_SEPARATOR in b):
            msg = f"pool {pool.name} blocks another owner's pools: {', '.join(foreign)}; it blocks only its own"
            raise ValueError(msg)
        if unknown := sorted(set(pool.blocks) - set(names)):
            msg = f"pool {pool.name} blocks unknown pools: {', '.join(unknown)}"
            raise ValueError(msg)


def pool_key(project: str, name: str) -> str:
    """Return the key of `project`'s pool `name`: `<project>/<pool>`, how the factory tells every pool apart."""
    return f"{project}{KEY_SEPARATOR}{name}"


def pool_owner(key: str) -> str:
    """Return the project owning the pool of `key` ("" for a key without an owner)."""
    owner, separator, _ = key.partition(KEY_SEPARATOR)
    return owner if separator else ""


def pool_slug(key: str) -> str:
    """Return the key as a queue or file name part: `<project>.<pool>`."""
    return key.replace(KEY_SEPARATOR, SLUG_SEPARATOR)


def keyed(project: str, pool: RunnerPoolSettings) -> RunnerPoolSettings:
    """Return `project`'s pool with its key as its `name` and the keys of the pools it blocks (never validated again)."""
    if KEY_SEPARATOR in pool.name:
        return pool
    return pool.model_copy(
        update={"name": pool_key(project, pool.name), "blocks": [pool_key(project, b) for b in pool.blocks]}
    )


def unkeyed(pool: RunnerPoolSettings) -> RunnerPoolSettings:
    """Return a keyed pool as its owner declares it: its own name, and the names of the pools it blocks."""

    def name(key: str) -> str:
        return key.rpartition(KEY_SEPARATOR)[2]

    return pool.model_copy(update={"name": name(pool.name), "blocks": [name(b) for b in pool.blocks]})


def find_pool(pools: Iterable[RunnerPoolSettings], key: str) -> RunnerPoolSettings | None:
    """Return the pool of `pools` whose name (its key, when keyed) is `key`; None when none is."""
    return next((p for p in pools if p.name == key), None)
