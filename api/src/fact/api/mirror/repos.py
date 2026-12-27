"""
Which repositories the mirror syncs: each `github` project's task repository, and those links are read in.

`synced_repos` reads every project's config. A sync pass, and a start, are about one project: `project_repos` reads that
one's alone, and keeps its task repository on its row (`projects.task_repo`), where the others' passes find who syncs a
repository their tasks name (`learn`).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from fact.api.project_home import HomeError, project_settings
from fact.api.quiet import is_quiet
from fact.core.enums import ProjectStatus
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from sqlalchemy import exists, func, not_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass(frozen=True)
class SyncedRepos:
    github: dict[str, tuple[str, str]] = field(default_factory=dict)  # lower-cased repo -> (repo, project)
    unreadable: tuple[
        str, ...
    ] = ()  # projects whose config could not be read this time (their repos are the last known)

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


async def links_reach_all(session: AsyncSession) -> bool:
    """
    Whether `link_repos` holds every active project's task repository: a link read before may be hidden for want of one.

    From the database alone; a project whose config was never read is `any_unread`'s.
    """
    read = exists().where(func.lower(TaskCursor.repo) == func.lower(Project.task_repo))
    unreached = (Project.status == ProjectStatus.ACTIVE, Project.task_repo != "", not_(read))
    return await session.scalar(select(Project.id).where(*unreached).limit(1)) is None


async def known_repos(session: AsyncSession, project: str) -> set[str]:
    """Return the task repositories `project` last synced: the repositories of its full rows in the mirror."""
    query = select(MirroredTask.repo).where(
        MirroredTask.project == project, MirroredTask.minimal.is_(False), MirroredTask.repo.is_not(None)
    )
    return {repo for repo in await session.scalars(query.distinct()) if repo}


async def synced_repos(
    session: AsyncSession, settings: Settings, refs: list[ProjectRef], app: GitHubApp | None = None
) -> SyncedRepos:
    """
    Read each registered project's `.fact/project.yaml` (its checkout, else its home on GitHub).

    A project whose config cannot be read or is invalid keeps the task repositories it last synced (those of its rows
    in the mirror) and is listed in `unreadable`: a failed read is not a project that stopped syncing, so nothing is
    demoted or dropped for it.
    """
    # every config is read before the session is used: no transaction of a caller that opened none waits on GitHub
    sources = {ref.name: await _task_repo(settings, ref, app) for ref in refs}
    github: dict[str, tuple[str, str]] = {}
    unreadable: list[str] = []
    for ref in refs:
        source = sources[ref.name]
        if isinstance(source, HomeError):
            repos = await known_repos(session, ref.name)
            log.warning("task_sync_project_unreadable", project=ref.name, error=str(source), kept=sorted(repos))
            unreadable.append(ref.name)
            for repo in repos:
                github.setdefault(repo.lower(), (repo, ref.name))
            continue
        if source is not None:
            github.setdefault(source.lower(), (source, ref.name))
    return SyncedRepos(github, tuple(unreadable))


async def _task_repo(settings: Settings, ref: ProjectRef, app: GitHubApp | None) -> str | HomeError | None:
    """Return the project's task repository, None without one, or why its config cannot be read."""
    try:
        source = (await project_settings(settings, ref, app)).task_source
    except HomeError as exc:
        return exc
    return source.repo if source is not None else None


async def project_repos(
    session: AsyncSession, settings: Settings, ref: ProjectRef, app: GitHubApp | None = None
) -> tuple[SyncedRepos, tuple[str, ...]]:
    """
    Read one project's config; return what it syncs, and which of those repositories its own pass reads. Commits.

    A repository several projects use is the first one's by name, as in `synced_repos`, and that one's pass reads it: a
    quiet one's is not (`fact.api.quiet`), so the next awake one's does.
    """
    unreadable: tuple[str, ...] = ()
    source = await _task_repo(settings, ref, app)
    if isinstance(source, HomeError):
        repos, unreadable = await known_repos(session, ref.name), (ref.name,)
        log.warning("task_sync_project_unreadable", project=ref.name, error=str(source), kept=sorted(repos))
    else:
        repos = {source} if source is not None else set()
        named = source or ""
        await session.execute(
            update(Project)
            .where(Project.name == ref.name, Project.task_repo.is_distinct_from(named))
            .values(task_repo=named)
            .execution_options(synchronize_session=False)
        )
    synced, reads = SyncedRepos(unreadable=unreadable), []
    for repo in sorted(repos):
        first, mine = await _sharing(session, repo, ref.name)
        synced.github[repo.lower()] = (repo, first)
        if mine:
            reads.append(repo)
    await session.commit()
    return synced, tuple(reads)


async def _syncing(session: AsyncSession, repos: set[str]) -> list[tuple[str, str, bool]]:
    """
    Return each active project syncing one of `repos` (lower-cased), by name, with that repository and if it is quiet.

    A project whose config no pass read yet (`task_repo` is NULL, as a quiet one's may stay) syncs the repositories of
    its full rows in the mirror, as in `known_repos`.
    """
    named, held = func.lower(Project.task_repo), func.lower(MirroredTask.repo)
    active = Project.status == ProjectStatus.ACTIVE
    read = select(Project.name, Project.task_repo, is_quiet()).where(active, named.in_(sorted(repos)))
    unread = (
        select(Project.name, MirroredTask.repo, is_quiet())
        .join(MirroredTask, MirroredTask.project == Project.name)
        .where(active, Project.task_repo.is_(None), MirroredTask.minimal.is_(False), held.in_(sorted(repos)))
        .distinct()
    )
    found = [*(await session.execute(read)).all(), *(await session.execute(unread)).all()]
    return sorted((name, repo or "", bool(asleep)) for name, repo, asleep in found)


async def _sharing(session: AsyncSession, repo: str, name: str) -> tuple[str, bool]:
    """Return the first project syncing `repo`, by name, and whether the pass of `name`, one of them, reads it."""
    quiet = {each: asleep for each, _, asleep in await _syncing(session, {repo.lower()})}
    if name not in quiet:  # its config could not be read, and names another repository than its rows
        asleep = await session.scalar(select(is_quiet()).select_from(Project).where(Project.name == name))
        quiet[name] = bool(asleep)
    return min(quiet), name == min(quiet, key=lambda each: (quiet[each], each))


async def learn(session: AsyncSession, synced: SyncedRepos, repos: Iterable[str]) -> None:
    """Add to `synced` who syncs each of `repos` it does not know, from the database alone."""
    if not (unknown := {repo.lower() for repo in repos} - synced.github.keys()):
        return
    for name, repo, _ in await _syncing(session, unknown):
        synced.github.setdefault(repo.lower(), (repo, name))


async def any_unread(session: AsyncSession) -> bool:
    """
    Whether an awake project's config was never read, so which repositories nobody syncs is not known.

    A quiet one's may stay unread for long: it syncs what `_syncing` knows of it, and holds back no other project.
    """
    unread = (Project.status == ProjectStatus.ACTIVE, Project.task_repo.is_(None), not_(is_quiet()))
    return await session.scalar(select(Project.id).where(*unread).limit(1)) is not None
