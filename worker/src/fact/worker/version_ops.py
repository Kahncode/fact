"""What the config version manager (`config_versions.py`) does to the outside world, and how it pins a version."""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from fact.worker.generation import Refused
from fact.worker.loader import ProjectWorkflows
from fact.worker.refusals import refusal_key


@dataclass(frozen=True)
class VersionOps:
    """What the manager does to the outside world, one callable each, so a test can stand in for Temporal and git."""

    start: Callable[[ProjectWorkflows], AbstractAsyncContextManager[object]]  # run the version's Temporal workers
    head: Callable[[str], Awaitable[str]]  # a home's default-branch SHA now
    tree: Callable[[ProjectWorkflows, str], Awaitable[str]]  # the `.fact/` tree hash at a SHA, in a version's clone
    load: Callable[[str, str, str], Awaitable[ProjectWorkflows]]  # load (and check) a project, home, at a SHA
    make_current: Callable[[ProjectWorkflows], Awaitable[None]]
    drained: Callable[[ProjectWorkflows], Awaitable[bool]]  # no run is pinned to the version any more
    refused: Callable[[Refused], Awaitable[None]]  # send the `error` notification
    replaced: Callable[[ProjectWorkflows | None, ProjectWorkflows], None]  # record (old, or None for a first, new)
    forgot: Callable[[ProjectWorkflows], None]  # record a drained version gone
    homes: Callable[[], Awaitable[dict[str, str]]] | None = None  # every registered project's home, read now
    drop: Callable[[str], Awaitable[None]] | None = None  # remove what is kept of a deleted project; raise to retry
    kept: Callable[[], Awaitable[set[str]]] | None = None  # the projects the worker still keeps something of on disk
    key: Callable[[Refused], str] = refusal_key  # a refusal's notification key (`refusals.refusal_key`)
    resolve: Callable[[str], Awaitable[None]] | None = None  # resolve the refusal keyed so: its cause passes now
    before_round: Callable[[], Awaitable[None]] | None = None  # a check of the machine each round (`docker info`)
    sweep: Callable[[set[str]], Awaitable[None]] | None = None  # resolve a past process's factory problems, but these
    # the SHA a project's repository base (`extends: {repo, ref}`) is at now, None without one (`bases.Bases.moved`)
    base: Callable[[str], Awaitable[str | None]] | None = None
    new_round: Callable[[], None] | None = None  # a round starts: each base's ref is asked once again


def base_sha_of(version: ProjectWorkflows) -> str | None:
    """Return the SHA of the version's repository base, None without one (`stock` moves only with the generation)."""
    return version.base.pinned_sha if version.base is not None else None


def pin(sha: str, base: str | None) -> str:
    """Return what a round settles a project at: its home SHA, with its repository base's SHA when it has one."""
    return sha if base is None else f"{sha}+{base}"
