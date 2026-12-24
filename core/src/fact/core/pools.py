"""
Runner pools: each owned by one project, declared in its `.fact/project.yaml`.

A project declares its pools in `pools` and its runs use all of them, by `priority` (`fact.core.pool_choice`).

A pool is configuration, not a process: its name, its priority and, if it has one, its cap on the runs going at once; how a machine runs
it is the runner's (`fact.core.runner_settings`), and only the runners holding its tokens serve it. Everywhere
the factory keys a pool (its pause, capacity, heartbeats, tokens, queues) it keys it by its owner and name together,
`<project>/<pool>` (`pool_key`): no pool serves two projects, and two projects may each have a pool `docker`. A pool
keyed so (`keyed`) carries the key as its `name`. Its runners poll `runner-<project>.<pool>`
(`fact.core.activity_contract.runner_queue`, `pool_slug`).

A `github` pool has no runners of its own: each run dispatches the project's runner workflow
(`.github/workflows/<workflow>` on its home's default branch), one GitHub Actions job per run, which polls only that
run's queue (`fact.core.activity_contract.github_runner_queue`) and runs its container as a runner running a pool
`docker` does, with fact's default limits.
"""

from collections.abc import Iterable
from datetime import timedelta
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_POOL = "local"  # the pool a project declaring none has and runs on
POOL_NAME = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"  # unique in its project; with it, it names the runner queue
KEY_SEPARATOR = "/"  # between a pool's owner and its name in its key, `<project>/<pool>`
SLUG_SEPARATOR = (
    "."  # the same in a queue or file name, `<project>.<pool>`: no pool name holds one, so it splits at its last
)
GITHUB_POOL = "github"  # a pool whose runs each dispatch a GitHub Actions job, the run's only runner
PoolType = Literal["github"]  # a pool's only type: `github`; a pool without one is served by its runners
RUNNERS = "runners"  # what `RunnerPoolSettings.served_by` says of a pool its runners serve
RUNNER_WORKFLOW = "fact-runner.yaml"  # the runner workflow a `github` pool dispatches, under `.github/workflows/`
GITHUB_JOB_LIMIT = timedelta(hours=6)  # GitHub's limit on a hosted runner's job: GitHub kills the job past it
JOB_DEADLINE_MARGIN = timedelta(minutes=30)  # a `github` pool's default: its runs start no step this close to the limit
GITHUB_ONLY_FIELDS = frozenset({"workflow", "job_deadline_margin"})


class RunnerPoolSettings(BaseModel):
    """
    A runner pool as its project declares it: its name, its priority among the project's pools and its cap.

    `max_concurrent_runs` is how many of its runs go at once, the only concurrency cap. Left out, the pool has none and
    its runners' free slots alone limit it; a `github` pool, whose runners advertise no slots, must state it.

    How a machine runs the pool (`docker` or `local`), its slots and the sandbox limits are each runner's own
    (`fact.core.runner_settings.RunnerPool`; `docs/spec/runner-pools.md`, A runner decides how it runs a pool), so a
    project's config never reaches another person's machine. A pool without `type` is served by the runners enrolled
    with its tokens. `github` dispatches its project's runner workflow `workflow` per run, whose job runs the run's
    container with fact's default limits; `workflow` and `job_deadline_margin` mean something only there.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=POOL_NAME)  # unique in its project; `keyed`: its key `<project>/<pool>`
    priority: int = 0  # among its project's pools: a run goes to the highest that can take it
    type: PoolType | None = None  # None: served by runners; `github`: one GitHub Actions job per run
    # its runs holding a slot, on every machine of the pool; None: no cap, its runners' free slots alone limit it
    max_concurrent_runs: int | None = Field(default=None, ge=1)
    # `github`: the runner workflow's file name under `.github/workflows/` of each project's home
    workflow: str = Field(default=RUNNER_WORKFLOW, pattern=r"^[A-Za-z0-9_.-]+\.ya?ml$")
    # `github`: how long before the job's limit (`GITHUB_JOB_LIMIT`) its run starts no new step and ends `needs_human`
    job_deadline_margin: timedelta = Field(default=JOB_DEADLINE_MARGIN, ge=timedelta(0), lt=GITHUB_JOB_LIMIT)

    @model_validator(mode="after")
    def _github_fields_only_on_github_pools(self) -> Self:
        if self.type != GITHUB_POOL and (misplaced := self._changed(GITHUB_ONLY_FIELDS)):
            msg = f"{', '.join(misplaced)}: only for type github"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _github_pools_state_their_cap(self) -> Self:
        if self.type == GITHUB_POOL and self.max_concurrent_runs is None:
            msg = "max_concurrent_runs: required for type github, whose runners advertise no free slots to limit it"
            raise ValueError(msg)
        return self

    def _changed(self, fields: Iterable[str]) -> list[str]:
        """Return those of `fields` set to other than their default: a full dump validates again."""
        return sorted(
            f for f in fields if getattr(self, f) != type(self).model_fields[f].get_default(call_default_factory=True)
        )

    @property
    def runner_workflow(self) -> str | None:
        """The runner workflow each run dispatches (`github`); None for a pool whose runners poll its queue."""
        return self.workflow if self.type == GITHUB_POOL else None

    @property
    def served_by(self) -> str:
        """What serves it, as the UI shows it: `github`, or `runners`."""
        return self.type or RUNNERS


def check_pools(pools: list[RunnerPoolSettings]) -> None:
    """Refuse an empty list and two pools of one name."""
    if not pools:
        msg = f"declare at least one pool (`pools` left out: one pool named `{DEFAULT_POOL}`)"
        raise ValueError(msg)
    names = [p.name for p in pools]
    if dupes := sorted({n for n in names if names.count(n) > 1}):
        msg = f"pool names must be unique: {', '.join(dupes)}"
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
    """Return `project`'s pool with its key as its `name` (never validated again)."""
    if KEY_SEPARATOR in pool.name:
        return pool
    return pool.model_copy(update={"name": pool_key(project, pool.name)})


def unkeyed(pool: RunnerPoolSettings) -> RunnerPoolSettings:
    """Return a keyed pool as its owner declares it: its own name."""
    return pool.model_copy(update={"name": pool.name.rpartition(KEY_SEPARATOR)[2]})


def find_pool(pools: Iterable[RunnerPoolSettings], key: str) -> RunnerPoolSettings | None:
    """Return the pool of `pools` whose name (its key, when keyed) is `key`; None when none is."""
    return next((p for p in pools if p.name == key), None)
