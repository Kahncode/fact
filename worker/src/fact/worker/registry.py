"""
The project registry, as a runner reads it: `GET /api/v1/runner/projects` (the worker never touches the database).

Its pool tokens pass that route: it lists the projects of its pools, whose workflows it serves
(`docs/spec/project-isolation.md`, Project isolation).

Read at start (the projects to serve), every config round (a project created meanwhile is loaded then) and by the
activities that need a project's local checkout.

Each read also keeps the heads the API recorded from GitHub's `push` webhook for each project's config
(`config_pushes`, `ApiRegistry.pushes`), which the config round compares instead of asking GitHub
(`fact.worker.config_heads`); a project the API answers none for (webhooks off) is asked every round.

An `onboarding` project (the list says its `status`) is skipped: it is a name and a home, with no config to load
until its home's `.fact/project.yaml` reads and the API activates it; the round after that loads it.
"""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

import httpx
from fact.core.api_paths import api_path
from fact.core.settings_sections import ProjectRef
from fact.worker.config_heads import RecordedPushes

ONBOARDING = "onboarding"


class Registry(Protocol):
    async def projects(self) -> list[ProjectRef]: ...
    async def get(self, name: str) -> ProjectRef | None: ...


def _ref(body: dict) -> ProjectRef:
    path = body.get("path")
    return ProjectRef(name=body["name"], home=body["home_repo"], path=Path(path) if path else None)


class ApiRegistry:
    """Read through the API; an unreachable API raises `httpx.HTTPError` (the client retries while it restarts)."""

    def __init__(self, http: httpx.AsyncClient, api_url: str, serving: Callable[[], bool] = lambda: True) -> None:
        self._http, self._base = http, api_path(api_url)
        self._serving = serving  # whether the runner serves a pool now: with none, no project is its own
        self._path = "/runner/projects"
        self.pushes: dict[str, RecordedPushes] = {}  # by project, as last read; none while webhooks are off

    async def projects(self) -> list[ProjectRef]:
        if not self._serving():
            return []
        response = await self._http.get(self._base + self._path)
        response.raise_for_status()
        listed = [p for p in response.json() if p.get("status") != ONBOARDING]
        self.pushes = {p["name"]: RecordedPushes.of(p["config_pushes"]) for p in listed if p.get("config_pushes")}
        return [_ref(p) for p in listed]

    async def get(self, name: str) -> ProjectRef | None:
        # the list, not `GET /projects/{project}`: that one also reads the project's settings, maybe from GitHub
        return next((r for r in await self.projects() if r.name == name), None)


class StaticRegistry:
    """A fixed list of projects (tests, and callers that already read the registry)."""

    def __init__(self, refs: Sequence[ProjectRef] = ()) -> None:
        self._refs = list(refs)

    async def projects(self) -> list[ProjectRef]:
        return list(self._refs)

    async def get(self, name: str) -> ProjectRef | None:
        return next((r for r in self._refs if r.name == name), None)
