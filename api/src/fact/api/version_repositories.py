"""
A config version's repositories, recorded for the project (`fact.api.repository_confirmations`).

`PUT /runner/projects/{project}/repositories` (`fact.api.routers.runner_projects`: a runner calls it for each new config
version it loads) records every repository the version's `.fact/project.yaml` lists, its scorers, its chats' choices
(`fact.api.chat_choices`), and the repository base it names (`base`, null for none), whose pushes GitHub's webhook then
records (`fact.api.config_pushes`). It checks nothing on GitHub: a repository it adds
waits for an admin of it to confirm it in the project's Settings, and no run gets a token for it until then; one
already recorded keeps its confirmation.
"""

from fact.api.config_pushes import ReportedBase, report_base
from fact.api.projects import set_repositories
from fact.api.scorer_tasks import keep_scorers
from fact.core.chat_choices import MAX_STEPS, StepChoices
from fact.core.models import Project
from fact.core.project_config import RepositoryConfig
from fact.core.scorers import ScorerSpec
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

MAX_REPOSITORIES = 50
MAX_SCORERS = 100


class VersionRepositories(BaseModel):
    repositories: list[RepositoryConfig] = Field(max_length=MAX_REPOSITORIES)  # as the version's project.yaml lists
    base: ReportedBase | None  # its repository base (`extends: {repo, ref}`), None without one or for `stock`
    # the scorers it defines (`.fact/scorers/`, its base's included) and the config version they score with
    scorers: list[ScorerSpec] = Field(max_length=MAX_SCORERS)
    config_version: str = Field(min_length=1, max_length=64)
    chat_choices: list[StepChoices] = Field(max_length=MAX_STEPS)  # its chats' choices (`fact.core.chat_choices`)


async def record_version(session: AsyncSession, project: Project, body: VersionRepositories) -> None:
    """Record a version's repositories, repository base, chats' choices and scorers."""
    await set_repositories(session, project, body.repositories)
    report_base(project, body.base)
    project.chat_choices = [c.model_dump(mode="json") for c in body.chat_choices]
    await keep_scorers(session, project, body.scorers, body.config_version)
