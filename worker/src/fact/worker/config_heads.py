"""
Where the config round reads each home's and base's head: GitHub's `push` webhook as the API recorded it, or GitHub.

With GitHub webhooks off (`fact dev`: the API answers no `config_pushes`), every round asks each home with
`git ls-remote` (`ask`) and each repository base through `Bases.moved`, as before. With them on, the API records the
head of each `push` to a project's home default branch and to its base's ref (`fact.api.webhooks.pushes`), and the
round takes that record, read with the registry (`fact.worker.registry.ApiRegistry.pushes`), instead of asking: a
recorded head that changed since the last ask is the new head, loaded that round. `git ls-remote` stays the fallback of
a lost delivery: a home or base is asked again once `worker.config_fallback_seconds` passed since it last was, and the
record read then becomes the baseline, so an older record never takes the place of a newer head GitHub answered.
A base the API knows no record of (another repository or ref than the version names: not reported yet) is asked every
round, as with webhooks off.
"""

import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from fact.worker.bases import Bases


@dataclass(frozen=True)
class RecordedPushes:
    """The heads the API recorded for a project's config (`config_pushes`), each None until a push came."""

    home_sha: str | None = None
    base_repo: str | None = None
    base_ref: str | None = None
    base_sha: str | None = None

    @classmethod
    def of(cls, body: Mapping[str, Any]) -> RecordedPushes:
        return cls(body.get("home_sha"), body.get("base_repo"), body.get("base_ref"), body.get("base_sha"))


@dataclass
class _Head:
    """One home's or base's head as the round knows it: when it was last asked, and the record read then."""

    asked_at: float
    baseline: str | None  # the recorded head when it was last asked: a different one is a newer push
    known: str  # the head the round takes now


class ConfigHeads:
    """The heads of every watched home and base, from the recorded pushes, asked again once the fallback is due."""

    def __init__(
        self,
        ask: Callable[[str], Awaitable[str]],
        bases: Bases,
        fallback_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ask, self._bases, self._fallback_s, self._clock = ask, bases, fallback_s, clock
        self._projects: dict[str, str] = {}  # home (lowercase) to its project, as the registry last listed it
        self._pushes: Mapping[str, RecordedPushes] = {}  # by project: none while webhooks are off
        self._homes: dict[str, _Head] = {}  # by project
        self._bases_known: dict[str, _Head] = {}  # by project

    def read(self, homes: Mapping[str, str], pushes: Mapping[str, RecordedPushes]) -> None:
        """Take the registry as this round read it: each project's home, and the pushes recorded for it."""
        self._projects = {home.lower(): project for project, home in homes.items()}
        self._pushes = pushes
        for known in (self._homes, self._bases_known):
            for project in set(known) - homes.keys():  # dropped: one registered again later is asked first
                del known[project]

    async def head(self, home: str) -> str:
        """Return the home's default-branch SHA: the recorded push, or `git ls-remote` when due (or webhooks off)."""
        project = self._projects.get(home.lower(), "")
        recorded = self._pushes.get(project)
        if recorded is None:
            return await self._ask(home)
        return await self._take(self._homes, project, recorded.home_sha, lambda: self._ask(home))

    async def base(self, project: str) -> str | None:
        """Return the SHA its repository base's ref is at, None without one: the recorded push, or asked when due."""
        extends = self._bases.extends_of(project)
        if extends is None:
            return None
        recorded = self._pushes.get(project)
        if (
            recorded is None
            or (recorded.base_repo or "").lower() != extends.repo.lower()
            or recorded.base_ref != extends.ref
        ):
            return await self._bases.moved(project)
        sha = await self._take(self._bases_known, project, recorded.base_sha, self._ask_base(project))
        self._bases.known(project, sha)  # a load this round resolves the base at it, with no `ls-remote`
        return sha

    def _ask_base(self, project: str) -> Callable[[], Awaitable[str]]:
        async def ask() -> str:
            sha = await self._bases.moved(project)
            assert sha is not None  # noqa: S101 - it names a repository base
            return sha

        return ask

    async def _take(
        self, heads: dict[str, _Head], project: str, recorded: str | None, ask: Callable[[], Awaitable[str]]
    ) -> str:
        """Ask when never asked or the fallback is due; else take a recorded head that moved since the last ask."""
        now, head = self._clock(), heads.get(project)
        if head is None or now - head.asked_at >= self._fallback_s:
            known = await ask()
            heads[project] = _Head(asked_at=now, baseline=recorded, known=known)
            return known
        if recorded is not None and recorded != head.baseline:
            head.baseline = head.known = recorded
        return head.known
