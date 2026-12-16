"""
The project registry, as the worker reads it: `GET /api/v1/projects` (the worker never touches the database).

A runner reads `GET /api/v1/runner/projects` instead, a `runner` route its pool token passes: the projects on its pool,
whose workflows it serves. The control worker serves the factory project alone (`FactoryRegistry`): every other
project's workflows run on its own runners (`docs/spec/project-isolation.md`, Project isolation).

Read at start (the projects to serve), every config round (a project created meanwhile is loaded then) and by the
activities that need a project's local checkout.

Each read also keeps the heads the API recorded from GitHub's `push` webhook for each project's config
(`config_pushes`, `ApiRegistry.pushes`), which the config round compares instead of asking GitHub
(`fact.worker.config_heads`); a project the API answers none for (webhooks off) is asked every round.

An `onboarding` project (`GET /projects` says its `status`) is skipped: it is a name and a home, with no config to load
until its onboarding run activates it; the round after that loads it. The runners' list holds active projects only.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import httpx
from fact.core.factory_project import is_factory
from fact.core.settings_sections import ProjectRef
from fact.worker.config_heads import RecordedPushes

API_PREFIX = "/api/v1"
ONBOARDING = "onboarding"


class Registry(Protocol):
    async def projects(self) -> list[ProjectRef]: ...
    async def get(self, name: str) -> ProjectRef | None: ...


def _ref(body: dict) -> ProjectRef:
    path = body.get("path")
    return ProjectRef(name=body["name"], home=body["home_repo"], path=Path(path) if path else None)


class ApiRegistry:
    """Read through the API; an unreachable API raises `httpx.HTTPError` (the client retries while it restarts)."""

    def __init__(self, http: httpx.AsyncClient, api_url: str, *, runner: bool = False) -> None:
        self._http, self._base = http, f"{api_url.rstrip('/')}{API_PREFIX}"
        self._path = "/runner/projects" if runner else "/projects"
        self.pushes: dict[str, RecordedPushes] = {}  # by project, as last read; none while webhooks are off

    async def projects(self) -> list[ProjectRef]:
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


class FactoryRegistry:
    """The control worker's view of `registry`: the factory project (`_factory`) alone, whatever else it lists."""

    def __init__(self, registry: Registry) -> None:
        self._registry = registry

    async def projects(self) -> list[ProjectRef]:
        return [r for r in await self._registry.projects() if is_factory(r.name)]

    async def get(self, name: str) -> ProjectRef | None:
        return await self._registry.get(name) if is_factory(name) else None
