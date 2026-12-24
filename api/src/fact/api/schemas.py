"""Response models of the API."""

from datetime import datetime
from typing import Any, Literal

from fact.core.budget import DaySpend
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

    reason: Literal["paused"]  # paused: by a person
    detail: str = ""


class ConfigPushes(BaseModel):
    """
    The heads of the last `push` to the project's config: its home default branch, and its repository base's ref.

    Recorded with GitHub webhooks on (`fact.api.webhooks.pushes`), each None until one came; the worker's config round
    compares them.
    """

    home_sha: str | None = None
    home_pushed_at: datetime | None = None
    base_repo: str | None = None  # the repository base the API knows of (`owner/name`), None without one
    base_ref: str | None = None
    base_sha: str | None = None
    base_pushed_at: datetime | None = None


class ProjectOut(BaseModel):
    id: int
    name: str
    home_repo: str
    path: str | None = None  # its local checkout, absolute; None without one
    repositories: list[RepositoryOut]
    # `onboarding` (a name and a home: the worker loads none of it, the scheduler and the task sync skip it) or `active`
    status: Literal["onboarding", "active"] = "active"
    paused: bool = False  # the scheduler starts none of its tasks (Run now still does)
    quiet: bool = False  # paused with no run or chat open: neither synced nor served by its runners (`fact.api.quiet`)
    # `public`: anyone reads it, read only (`PUT /projects/{project}/visibility`); `private` by default
    visibility: Literal["private", "public"] = "private"
    # the most the viewer may do to it (`fact.api.auth.access.access_of`, from `can`): `admin` (Settings, visibility,
    # delete), `write`, or `read` only (a `viewer` role, an anonymous visitor of a public project): the UI never infers it
    access: Literal["read", "write", "admin"] = "read"
    held: list[RunsHeld] = Field(
        default_factory=list
    )  # why its new runs are held, if they are: paused, then the usage limit
    open_runs: int = 0  # its runs queued, running or waiting: while any is open it cannot be deleted
    # it has nothing to start (`fact.api.starved`): no run going but those waiting on a person, no task next up, no
    # problem that holds its runs
    starved: bool = False
    # None while GitHub webhooks are off: the worker then asks each home with `git ls-remote` every config round
    config_pushes: ConfigPushes | None = None
    # its first sync is asked for and not done yet: the sync service has not read its GitHub issues whole
    # (`fact.api.sync.first_sync`); never for a project with fact's own tasks
    first_sync_requested: bool = False


class ProjectDetail(ProjectOut):
    """A project with its project-wide settings, as its `.fact/project.yaml` has them now."""

    settings: dict[str, Any] | None = None  # None when they cannot be read: `settings_error` says why
    settings_error: str | None = None
    # where each top-level setting is written in `.fact/project.yaml` (`fact.api.config_lines`); a setting at its
    # default is not written, so it has none; empty when the file cannot be read
    settings_lines: dict[str, LineRange] = Field(default_factory=dict)
    # its own pools, keyed `<project>/<pool>`, the highest priority first: the order its runs are offered to them
    pools: list[PoolLoad] = Field(default_factory=list)
    spend: DaySpend | None = None  # its spend since 00:00 UTC against its `budget_usd_per_day` (`fact.api.budgets`)
