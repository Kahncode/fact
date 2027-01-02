"""
The projects a test's factory has, and the fake GitHub's contents API serving each one's `.fact/` from its home.

A test's settings helper declares them (`declare_home`: a name, a home and the folder holding the home's files), the
`app` fixture registers them as rows once the API started (`register_homes`), and every fake GitHub answers the reads
of their files (`home_contents`), from the folder as it is then. The API caches what it read: a test that changes a
file between two reads calls `forget_configs` or `forget_workflows`. Each test starts
from no declared home (`conftest.py`).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

import httpx
from fact.api import organizations
from fact.api.projects import set_repositories
from fact.api.repository_confirmations import confirm
from fact.core.config_files import ConfigError
from fact.core.github import GitHubAppConfigError, Installation, InstallationToken, github_client
from fact.core.models import Project, Repository
from fact.core.project_config import load_project_config
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@dataclass(frozen=True)
class DeclaredHome:
    name: str  # the project
    repo: str  # its home, `owner/repo`
    folder: Path | None  # the home's files; None: GitHub serves none


_declared: dict[str, DeclaredHome] = {}  # by project


def forget_homes() -> None:
    _declared.clear()


def declare_home(name: str, repo: str, folder: Path | None = None) -> None:
    """Have the test's `app` register project `name`, its home `repo` holding what `folder` does (None: no file)."""
    _declared[name] = DeclaredHome(name, repo, folder)


def declared_refs() -> list[ProjectRef]:
    return [ProjectRef(name=h.name, home=h.repo) for h in _declared.values()]


def _folder(repo: str) -> Path | None:
    return next((h.folder for h in _declared.values() if h.repo == repo and h.folder is not None), None)


def home_contents(request: httpx.Request) -> httpx.Response | None:
    """Answer a read of a declared home's file or folder (`GET /repos/{repo}/contents/{path}`); None for any other."""
    repo, found, path = request.url.path.removeprefix("/repos/").partition("/contents/")
    folder = _folder(repo) if found else None
    if folder is None:
        return None
    target = folder / path
    if target.is_file():
        return httpx.Response(200, text=target.read_text(encoding="utf-8"))
    if target.is_dir():
        items = [{"name": p.name, "type": "dir" if p.is_dir() else "file"} for p in sorted(target.iterdir())]
        return httpx.Response(200, json=items)
    return httpx.Response(404, json={"message": "Not Found"})


class HomeFiles:
    """The contents API of a fake GitHub: the files of the homes a test declares, none else."""

    contents_status = 200  # another fails every read, as a GitHub outage would

    def contents(self, request: httpx.Request) -> httpx.Response:
        if self.contents_status != 200:  # noqa: PLR2004 - HTTP OK
            return httpx.Response(self.contents_status, json={"message": "unavailable"})
        return home_contents(request) or httpx.Response(404, json={"message": "Not Found"})


class HomesApp:
    """The GitHub App of a test that fakes no other: it reads the declared homes' files, and is not configured else."""

    async def installation_token(self, full_name: str) -> InstallationToken:
        if _folder(full_name) is None:
            self.refuse()
        return InstallationToken(
            f"tok-{full_name}", datetime(2099, 1, 1, tzinfo=UTC), Installation(1, full_name.split("/", maxsplit=1)[0])
        )

    def api_client(self, token: str | None) -> httpx.AsyncClient:
        return github_client(token, api_url="https://gh.test", transport=httpx.MockTransport(self._handle))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        return home_contents(request) or httpx.Response(404, json={"message": "Not Found"})

    @staticmethod
    def refuse() -> NoReturn:
        msg = "no GitHub App in tests"
        raise GitHubAppConfigError(msg)

    def __getattr__(self, name: str) -> Callable[..., Awaitable[None]]:
        """Return any other method of the App: each says it is not configured."""

        async def refused(*_args: object, **_kwargs: object) -> None:
            self.refuse()

        return refused


async def register_homes(settings: Settings, sessions: async_sessionmaker[AsyncSession]) -> None:
    """Register each declared project as activation leaves one: active, in `default`, its home alone confirmed."""
    async with sessions() as session, session.begin():
        organization = await organizations.ensure(session)
        known = set(await session.scalars(select(Project.name)))  # a test's second start has them already
        for home in _declared.values():
            if home.name in known:
                continue
            internal = settings.is_dev_environment()
            project = Project(name=home.name, home_repo=home.repo, internal=internal, organization=organization)
            session.add(project)
            await session.flush()
            if home.folder is None:
                continue
            try:
                config = load_project_config(home.folder)
            except ConfigError:
                continue  # a home whose config does not read: no repository recorded
            await set_repositories(session, project, config.repositories)
            await session.flush()
            rows = await session.scalars(select(Repository).where(Repository.project_id == project.id))
            for row in rows:
                if row.full_name == home.repo:
                    confirm(row, None)
