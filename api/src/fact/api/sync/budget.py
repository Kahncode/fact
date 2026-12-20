"""
A sync pass's limits: its time box, and the GitHub rate budget left to each installation.

GitHub answers every request with the budget left of its resource (`X-RateLimit-Resource`: `core` for REST, `graphql`)
and when it resets. A repository whose budget seen last is under `task_sync.rate_floor` is skipped until that reset;
the budgets are kept on each task repository's cursor, so the next pass knows them. A budget is the installation's,
seen through one repository's token: repositories of one installation each keep their own copy.
"""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from fact.api.mirror.repos import SyncedRepos
from fact.core.github.app import GitHubApp
from sqlalchemy.ext.asyncio import AsyncSession


class Deadline:
    """The pass's time box: `passed` once `seconds` went by since it was made, or once `stopped` (the service stops)."""

    def __init__(
        self, seconds: float, clock: Callable[[], float] = time.monotonic, stopped: Callable[[], bool] | None = None
    ) -> None:
        self._clock, self._stopped = clock, stopped
        self._end = clock() + seconds

    def passed(self) -> bool:
        return self._clock() >= self._end or (self._stopped is not None and self._stopped())


async def _anyone(_repo: str) -> bool:
    return True


# Called before a pass reads a task repository: whether it may (the full pass skips the one a first sync reads)
type Claim = Callable[[str], Awaitable[bool]]


@dataclass
class Budgets:
    floor: int
    wall: Callable[[], float] = time.time  # GitHub's resets are epoch seconds
    seen: dict[str, dict[str, dict[str, int]]] = field(default_factory=dict)  # repo (lower) -> resource -> budget

    def load(self, repo: str, budgets: dict[str, Any] | None) -> None:
        if budgets:
            self.seen.setdefault(repo.lower(), {}).update(budgets)

    def of(self, repo: str) -> dict[str, dict[str, int]]:
        return dict(self.seen.get(repo.lower(), {}))

    def low(self, repo: str, resource: str) -> bool:
        """Whether `repo`'s installation has less than the floor left of `resource` until its reset."""
        budget = self.seen.get(repo.lower(), {}).get(resource)
        return budget is not None and budget["remaining"] < self.floor and budget["reset"] > self.wall()

    def hook(self, repo: str) -> Callable[[httpx.Response], Awaitable[None]]:
        """Return a response hook recording the budget each answer carries."""

        async def record(response: httpx.Response) -> None:
            headers = response.headers
            if "X-RateLimit-Remaining" not in headers or "X-RateLimit-Reset" not in headers:
                return
            resource = headers.get("X-RateLimit-Resource", "core")
            budget = {"remaining": int(headers["X-RateLimit-Remaining"]), "reset": int(headers["X-RateLimit-Reset"])}
            self.seen.setdefault(repo.lower(), {})[resource] = budget

        return record


@dataclass(frozen=True)
class SyncContext:
    """What every step of one pass works with."""

    session: AsyncSession
    app: GitHubApp
    synced: SyncedRepos
    budgets: Budgets
    deadline: Deadline
    claim: Claim = _anyone
