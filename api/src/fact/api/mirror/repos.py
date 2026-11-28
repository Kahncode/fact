"""Which repositories the mirror syncs: each `github` project's task repository, and the `files` projects."""

import asyncio
from dataclasses import dataclass, field

from fact.core.logging import get_logger
from fact.core.project_config import ConfigError, load_project_config
from fact.core.settings import ProjectRef, Settings, project_path

log = get_logger(__name__)


@dataclass(frozen=True)
class SyncedRepos:
    github: dict[str, tuple[str, str]] = field(default_factory=dict)  # lower-cased repo -> (repo, project)
    files: list[ProjectRef] = field(default_factory=list)  # projects whose tasks are files

    def project_of(self, repo: str) -> str | None:
        """Return the project whose task repository `repo` is; None when no project syncs it."""
        found = self.github.get(repo.lower())
        return found[1] if found else None


def _read(settings: Settings) -> SyncedRepos:
    synced = SyncedRepos()
    for ref in settings.projects:
        path = project_path(ref)
        if path is None:
            continue
        try:
            source = load_project_config(path).task_source
        except ConfigError as exc:
            log.warning("task_sync_project_skipped", project=ref.name, error=str(exc))
            continue
        if source.kind == "files":
            synced.files.append(ref)
        elif source.repo is not None:
            synced.github.setdefault(source.repo.lower(), (source.repo, ref.name))
    return synced


async def synced_repos(settings: Settings) -> SyncedRepos:
    """Read every registered project's `.fact/project.yaml`; a project without a checkout or a valid config syncs nothing."""
    return await asyncio.to_thread(_read, settings)
