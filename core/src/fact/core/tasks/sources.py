"""`source_for`: the `TaskSource` a project's config names, above the interface and the sources that implement it."""

from collections.abc import Collection

from fact.core.github import app as github_app
from fact.core.github.access import GitHubAccess
from fact.core.project_config import ProjectConfig
from fact.core.settings import Settings
from fact.core.tasks.base import TaskSource
from fact.core.tasks.github_issues import GitHubIssuesSource


def source_for(
    config: ProjectConfig, settings: Settings, *, app: GitHubAccess | None = None, link_repos: Collection[str] = ()
) -> TaskSource | None:
    """
    Return the task source the project's `.fact/project.yaml` names; None when it names none (internal tasks only).

    A `github` source uses `app` (a project run's control activities pass their run-scoped access), else the process's shared App (`GitHubAppConfigError` while it is not configured). `link_repos`:
    the task repositories the shared App also reads an issue's links in; a run's access reaches its own project's alone.
    """
    source = config.task_source
    if source is None:
        return None
    if app is not None:
        return GitHubIssuesSource(source.repo, app)
    shared = github_app.shared_app(settings)
    return GitHubIssuesSource(source.repo, shared, lambda repo: shared.links_token(repo, link_repos))
