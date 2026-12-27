"""Which repositories the mirror syncs: each `github` project's task repository, and those links are read in."""

from collections.abc import Collection
from dataclasses import dataclass, field

from fact.api.project_home import HomeError, project_settings
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass(frozen=True)
class SyncedRepos:
    github: dict[str, tuple[str, str]] = field(default_factory=dict)  # lower-cased repo -> (repo, project)
    unreadable: tuple[
        str, ...
    ] = ()  # projects whose config could not be read this time (their repos are the last known)
    # lower-cased repos only skipped projects read (`fact.api.quiet`): the pass neither reads them nor acts on them
    asleep: frozenset[str] = frozenset()

    def project_of(self, repo: str) -> str | None:
        """Return the project whose task repository `repo` is; None when no project syncs it."""
        found = self.github.get(repo.lower())
        return found[1] if found else None


async def link_repos(session: AsyncSession) -> list[str]:
    """
    Return the task repositories an issue's links are read in (`GitHubApp.links_token`): those with a sync cursor.

    From the database alone, as every read of an issue asks: no project's config is read for it.
    """
    return list(await session.scalars(select(TaskCursor.repo).order_by(TaskCursor.repo)))


async def links_reach_all(session: AsyncSession, synced: SyncedRepos) -> bool:
    """Whether `link_repos` holds every repository of `synced`: a link read before may be hidden for want of one."""
    return synced.github.keys() <= {repo.lower() for repo in await link_repos(session)}


async def known_repos(session: AsyncSession, project: str) -> set[str]:
    """Return the task repositories `project` last synced: the repositories of its full rows in the mirror."""
    query = select(MirroredTask.repo).where(
        MirroredTask.project == project, MirroredTask.minimal.is_(False), MirroredTask.repo.is_not(None)
    )
    return {repo for repo in await session.scalars(query.distinct()) if repo}


async def synced_repos(
    session: AsyncSession,
    settings: Settings,
    refs: list[ProjectRef],
    app: GitHubApp | None = None,
    skip: Collection[str] = (),
) -> SyncedRepos:
    """
    Read each registered project's `.fact/project.yaml` (its checkout, else its home on GitHub).

    A project whose config cannot be read or is invalid keeps the task repositories it last synced (those of its rows
    in the mirror) and is listed in `unreadable`: a failed read is not a project that stopped syncing, so nothing is
    demoted or dropped for it, and nothing that waits on its repositories is held for being unsynced.

    The projects of `skip` have their config left unread: they keep their last known repositories too, `asleep` unless
    another project reads them.
    """
    # every config is read before the session is used: no transaction of a caller that opened none waits on GitHub
    sources = {ref.name: await _task_source(settings, ref, app) for ref in refs if ref.name not in skip}
    github: dict[str, tuple[str, str]] = {}
    unreadable: list[str] = []
    awake: set[str] = set()
    for ref in refs:
        if ref.name in skip:
            for repo in await known_repos(session, ref.name):
                github.setdefault(repo.lower(), (repo, ref.name))
            continue
        source = sources[ref.name]
        if isinstance(source, HomeError):
            repos = await known_repos(session, ref.name)
            log.warning("task_sync_project_unreadable", project=ref.name, error=str(source), kept=sorted(repos))
            unreadable.append(ref.name)
            for repo in repos:
                github.setdefault(repo.lower(), (repo, ref.name))
                awake.add(repo.lower())
            continue
        if source is not None:
            awake.add(source.lower())
            github.setdefault(source.lower(), (source, ref.name))
    return SyncedRepos(github, tuple(unreadable), frozenset(github) - awake)


async def _task_source(settings: Settings, ref: ProjectRef, app: GitHubApp | None) -> str | HomeError | None:
    """Return the project's task repository, None without one, or why its config cannot be read."""
    try:
        source = (await project_settings(settings, ref, app)).task_source
    except HomeError as exc:
        return exc
    return source.repo if source is not None else None
