"""
Who is a maintainer of a repository: a person with `write`, `maintain` or `admin` on it (the triage role is not).

One rule for every reader (`fact.worker.reviews.Maintainers`, `fact.core.tasks.issue_trust`):
`GET /repos/{repo}/collaborators/{login}/permission`, whose `permission` reports `maintain` as `write` and `triage` as
`read`. A 404 (not a collaborator, or no such user) means not a maintainer; any other failure raises, so nobody is
counted a maintainer by default.

`MaintainerCache` keeps each answer for `ttl` in its process: losing it costs only lookups.
"""

import time
from datetime import timedelta

import httpx
from fact.core.github.client import GitHubNotFoundError

MAINTAINER_PERMISSIONS = frozenset({"admin", "write"})  # GitHub reports `maintain` as `write` here
CACHE_TTL = timedelta(minutes=5)  # a revoked access counts again at most this long


async def is_maintainer(client: httpx.AsyncClient, repo: str, login: str) -> bool:
    """Whether `login` has write access to `repo` ("owner/name"); a failed lookup raises."""
    try:
        body = (await client.get(f"/repos/{repo}/collaborators/{login}/permission")).json()
    except GitHubNotFoundError:
        return False
    return body.get("permission") in MAINTAINER_PERMISSIONS


class MaintainerCache:
    """`is_maintainer` answers kept for `ttl`, by repository and login (case-insensitive)."""

    def __init__(self, ttl: timedelta = CACHE_TTL) -> None:
        self._ttl = ttl.total_seconds()
        self._known: dict[tuple[str, str], tuple[bool, float]] = {}

    async def check(self, client: httpx.AsyncClient, repo: str, login: str) -> bool:
        key, now = (repo.lower(), login.lower()), time.monotonic()
        known = self._known.get(key)
        if known is not None and now - known[1] < self._ttl:
            return known[0]
        answer = await is_maintainer(client, repo, login)
        self._known[key] = (answer, now)
        return answer

    def clear(self) -> None:
        self._known.clear()


MAINTAINERS = MaintainerCache()  # the process's
