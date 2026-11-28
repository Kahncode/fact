"""Response models of the API."""

from typing import Any

from pydantic import BaseModel, ConfigDict


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    full_name: str
    role: str | None
    default_branch: str
    merge_order: int


class ProjectOut(BaseModel):
    id: int
    name: str
    home_repo: str
    path: str | None = None  # its local checkout, absolute; None without one
    repositories: list[RepositoryOut]


class ProjectDetail(ProjectOut):
    """A project with its project-wide settings, as its `.fact/project.yaml` has them now."""

    settings: dict[str, Any] | None = None  # None when they cannot be read: `settings_error` says why
    settings_error: str | None = None
