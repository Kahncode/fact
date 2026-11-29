"""Which repositories the mirror syncs: each `github` project's task repository, and the `files` projects."""

from dataclasses import dataclass, field

from fact.api.project_home import HomeError, project_settings
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings import ProjectRef, Settings

log = get_logger(__name__)


@dataclass(frozen=True)
class SyncedRepos:
    github: dict[str, tuple[str, str]] = field(default_factory=dict)  # lower-cased repo -> (repo, project)
    files: list[ProjectRef] = field(default_factory=list)  # projects whose tasks are files

    def project_of(self, repo: str) -> str | None:
        """Return the project whose task repository `repo` is; None when no project syncs it."""
        found = self.github.get(repo.lower())
        return found[1] if found else None


async def synced_repos(settings: Settings, refs: list[ProjectRef], app: GitHubApp | None = None) -> SyncedRepos:
    """
    Read each registered project's `.fact/project.yaml` (its checkout, else its home on GitHub).

    A project whose config cannot be read or is invalid syncs nothing this time.
    """
    synced = SyncedRepos()
    for ref in refs:
        try:
            source = (await project_settings(settings, ref, app)).task_source
        except HomeError as exc:
            log.warning("task_sync_project_skipped", project=ref.name, error=str(exc))
            continue
        if source.kind == "files":
            synced.files.append(ref)
        elif source.repo is not None:
            synced.github.setdefault(source.repo.lower(), (source.repo, ref.name))
    return synced
