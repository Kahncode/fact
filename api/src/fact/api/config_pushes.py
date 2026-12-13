"""
What the API knows of a project's config heads: the pushes GitHub's webhook recorded, and the base its runner reported.

`pushes_of` answers them with the project in the registry the worker reads each config round (`GET /api/v1/projects`,
`GET /api/v1/runner/projects`), None while GitHub webhooks are off (`github_webhooks`): the worker then asks each home
and base with `git ls-remote` every round. `report_base` keeps the repository base (`extends: {repo, ref}`) a new
config version names, which a runner sends with its repositories, so a `push` to that ref is recorded for the project
(`fact.api.webhooks.pushes`); a base it no longer names forgets the head recorded for it.
"""

from fact.api.schemas import ConfigPushes
from fact.core.models import Project
from fact.core.project_extends import REPOSITORY
from fact.core.settings import Settings
from pydantic import BaseModel, Field


class ReportedBase(BaseModel):
    """A config version's repository base, as its `.fact/project.yaml` names it (`stock` is never one)."""

    repo: str = Field(pattern=REPOSITORY, max_length=200)  # `owner/name`
    ref: str = Field(min_length=1, max_length=255)  # a branch, a tag or a SHA, as written


def pushes_of(settings: Settings, project: Project) -> ConfigPushes | None:
    """Return the project's recorded config heads, None while webhooks are off (nothing records them)."""
    if not settings.github_webhooks:
        return None
    return ConfigPushes(
        home_sha=project.home_pushed_sha,
        home_pushed_at=project.home_pushed_at,
        base_repo=project.base_repo,
        base_ref=project.base_ref,
        base_sha=project.base_pushed_sha,
        base_pushed_at=project.base_pushed_at,
    )


def report_base(project: Project, base: ReportedBase | None) -> None:
    """Keep the repository base a new version names; a different one (or none) forgets the head recorded for it."""
    repo, ref = (base.repo, base.ref) if base is not None else (None, None)
    if (project.base_repo or "").lower() == (repo or "").lower() and project.base_ref == ref:
        return
    project.base_repo, project.base_ref = repo, ref
    project.base_pushed_sha, project.base_pushed_at = None, None
