"""
A repository is confirmed once (`docs/spec/hosting.md`): only a confirmed repository gets a run's tokens.

Registering a project checks `admin` on its home (`fact.api.home_admin`), but its `.fact/project.yaml` may name other
repositories, which the App may reach though someone else owns them. So every repository a project names is recorded
(`repositories` rows: activation, the runner's record of each config version, the API's refresh of a local
checkout), and one is *confirmed* once a project admin who is `admin` on it on GitHub confirmed it (`confirm`,
`repositories.confirmed_by` and `confirmed_at`). The home is confirmed by its registration. A config change that adds
no repository changes no confirmation, and runs never check GitHub: they read the rows.

Only what is confirmed reaches a run (`admitted`): a run's workspace and its GitHub tokens hold the repositories its
`.fact/project.yaml` lists that are its home or a confirmed row. `waiting` lists the others, which the project's
Settings show with Confirm. A project on a local checkout (`path`) is the machine owner's: it is not filtered and
nothing of it waits.

Where the API itself acts on GitHub with the App, whose reach is every installation, it takes a project's repositories
from `project_repositories` (`usable` in a query), never from what a runner recorded: a run's change set names whatever
repository its runner says, and so does a config version's repository list until someone confirms it.
"""

from collections.abc import Iterable
from datetime import UTC, datetime

from fact.core.models import Project, Repository
from fact.core.project_config import RepositoryConfig
from fact.core.settings import project_path
from fact.core.settings_sections import ProjectRef
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


def is_confirmed(row: Repository, home: str) -> bool:
    """Whether the row may get a run's tokens: the project's home, or a repository an admin of it confirmed."""
    return row.confirmed_at is not None or row.full_name.lower() == home.lower()


async def admitted(
    session: AsyncSession, ref: ProjectRef, repositories: list[RepositoryConfig]
) -> list[RepositoryConfig]:
    """Keep the repositories of `repositories` that are confirmed: the project's home and its confirmed rows."""
    known = await confirmed_names(session, ref)
    return [r for r in repositories if known is None or r.full_name.lower() in known]


async def confirmed_names(session: AsyncSession, ref: ProjectRef) -> set[str] | None:
    """Return the project's confirmed repositories, lowercased (its home and its confirmed rows); None: every one."""
    if project_path(ref) is not None:
        return None
    known = {ref.home.lower()}
    project = await session.scalar(select(Project).where(func.lower(Project.name) == ref.name.lower()))
    if project is not None:
        query = select(Repository.full_name).where(
            Repository.project_id == project.id, Repository.confirmed_at.is_not(None)
        )
        known |= {name.lower() for name in await session.scalars(query)}
    return known


def usable() -> ColumnElement[bool]:
    """Match, in a query joining `Repository` and `Project`, the rows the App may act on for that project."""
    return or_(
        Repository.confirmed_at.is_not(None),
        func.lower(Repository.full_name) == func.lower(Project.home_repo),
        func.coalesce(Project.path, "") != "",  # a local checkout: the machine owner's, nothing waits
    )


async def project_repositories(session: AsyncSession, project: Project) -> list[str]:
    """Return the repositories the App may act on for the project (`usable`), its home first."""
    query = (
        select(Repository.full_name)
        .join(Project, Project.id == Repository.project_id)
        .where(Repository.project_id == project.id, usable())
    )
    others = [name for name in await session.scalars(query) if name.lower() != project.home_repo.lower()]
    return [project.home_repo, *others]


async def outside_project(session: AsyncSession, project: Project, repos: Iterable[str]) -> list[str]:
    """Return those of `repos` that are none of the project's (`project_repositories`), each once, sorted."""
    own = {name.lower() for name in await project_repositories(session, project)}
    return sorted({repo for repo in repos if repo.lower() not in own})


async def waiting(session: AsyncSession, project: Project) -> list[Repository]:
    """Return the project's repositories no admin of them has confirmed yet, by name; none on a local checkout."""
    if project.path:
        return []
    query = select(Repository).where(Repository.project_id == project.id).order_by(Repository.full_name)
    return [r for r in await session.scalars(query) if not is_confirmed(r, project.home_repo)]


def confirm(row: Repository, user_id: int | None) -> None:
    """Record that `user_id` (None: no person, the home of a project the factory registered) confirmed the row now."""
    if row.confirmed_at is None:
        row.confirmed_by, row.confirmed_at = user_id, datetime.now(UTC)
