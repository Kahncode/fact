"""Response models of the API."""

from datetime import datetime
from typing import Any, Literal

from fact.core.scheduler import PoolLoad
from pydantic import BaseModel, ConfigDict, Field


class LineRange(BaseModel):
    """Lines of a file, from 1, both included."""

    start: int
    end: int


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    full_name: str
    role: str | None
    default_branch: str
    merge_order: int


class RunsHeld(BaseModel):
    """Why the scheduler starts no new run of a project now (the Home banners); runs already going continue."""

    reason: Literal["paused", "usage"]  # paused: by a person; usage: a Claude usage window is inside its reserve
    until: datetime | None = None  # usage: no start before this (the window's reset); None for paused
    detail: str = ""


class ProjectOut(BaseModel):
    id: int
    name: str
    home_repo: str
    path: str | None = None  # its local checkout, absolute; None without one
    repositories: list[RepositoryOut]
    paused: bool = False  # the scheduler starts none of its tasks (Run now still does)
    held: list[RunsHeld] = Field(
        default_factory=list
    )  # why its new runs are held, if they are: paused, then the usage limit


class ProjectDetail(ProjectOut):
    """A project with its project-wide settings, as its `.fact/project.yaml` has them now."""

    settings: dict[str, Any] | None = None  # None when they cannot be read: `settings_error` says why
    settings_error: str | None = None
    # where each top-level setting is written in `.fact/project.yaml` (`fact.api.config_lines`); a setting at its
    # default is not written, so it has none; empty when the file cannot be read
    settings_lines: dict[str, LineRange] = Field(default_factory=dict)
    pool: PoolLoad | None = None  # the runner pool `settings.runner_pool` names; None when the factory has none by it
