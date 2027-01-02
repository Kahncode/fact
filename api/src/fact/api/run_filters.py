"""
The filters of the runs list (`GET /api/v1/runs`), as SQL conditions but `status`, which the list itself reads.

The filters Insights links to (`version`, `stage`, attempts, `failed_stage`, `needed_person`, `merge`, `bucket`,
`merged_since`, `merged_until` and `merged_by` for the change sets merged per day, `ended_since` and `ended_until` for
how long a run takes and what a run costs, `cost_since` and `cost_until` for cost per day) are the
expressions Insights counts with (`fact.api.run_predicates`); a version is a workflow version as Insights numbers it
(`fact.api.insight_versions`).
"""

from collections.abc import Collection
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from fact.api.insight_versions import version_shapes
from fact.api.run_predicates import (
    Bucket,
    Merge,
    MergedBy,
    attempts_between,
    cost_between,
    ended_between,
    failed_at,
    in_bucket,
    merged_as,
    merged_between,
    merged_by,
    needed_no_person,
    needed_person,
)
from fact.core.enums import OPEN_RUN_STATUSES, RunOutcome, StartedBy
from fact.core.model_columns import as_utc
from fact.core.models import Project, Run
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import ColumnElement, Select, false, select
from sqlalchemy.ext.asyncio import AsyncSession

PAUSED = "paused"  # the `status` filter's value for the runs that read Paused


class RunSort(StrEnum):
    NEWEST = "newest"  # active runs first, then the newest
    COST = "cost"  # the most expensive first
    DURATION = "duration"  # the longest first (`ended_at - started_at`), runs not ended last


class ProjectRunFilter(BaseModel):
    """The Runs page's filters (`docs/spec/ui-runs.md`, Runs: Runs); all are ANDed."""

    status: str | None = None  # a `RunStatus`, or `paused`; the open ones leave the paused runs out
    open: bool | None = None  # runs not finished, the paused ones included (false: the finished ones)
    outcome: RunOutcome | None = None
    started_by: StartedBy | None = None
    # one value or several (`?workflow_type=a&workflow_type=b`), matching any; `str` keeps the published type
    workflow_type: str | list[str] | None = None
    task_key: str | None = None  # one task's runs
    workflow_id: str | None = None
    since: datetime | None = None  # created at or after
    until: datetime | None = None  # created before
    # What Insights links to (`fact.api.run_predicates`). `version` needs one `workflow_type` and a project.
    version: Annotated[int, Field(ge=1)] | None = None  # the workflow version, as Insights numbers it
    stage: str | None = None  # runs that reached the stage; the attempts filters count there
    attempts: Annotated[int, Field(ge=1)] | None = None  # exactly this many attempts at `stage`
    min_attempts: Annotated[int, Field(ge=1)] | None = None
    max_attempts: Annotated[int, Field(ge=1)] | None = None
    failed_stage: str | None = None  # runs that failed at the stage
    needed_person: bool | None = None  # finished runs a person had to act on (false: finished runs none did)
    merge: Merge | None = None  # how the change set merged (its change set output): auto merged or human review
    bucket: Bucket | None = None  # how the run ended, as Insights' runs per day stacks it
    merged_since: datetime | None = None  # a change set of the run merged at or after
    merged_until: datetime | None = None  # a change set of the run merged before
    merged_by: MergedBy | None = None  # a merged run a person acted on before the merge, or no one
    ended_since: datetime | None = None  # ended at or after: How long a run takes and What a run costs count its day
    ended_until: datetime | None = None  # ended before
    cost_since: datetime | None = None  # a step cost per day counts ended at or after
    cost_until: datetime | None = None  # a step cost per day counts ended before
    sort: RunSort | None = None  # the order; newest (active first) without

    @model_validator(mode="after")
    def _attempts_at_a_stage(self) -> Self:
        if self.stage is None and any(v is not None for v in (self.attempts, self.min_attempts, self.max_attempts)):
            msg = "`attempts`, `min_attempts` and `max_attempts` count at a `stage`: name one"
            raise ValueError(msg)
        if self.version is not None and not isinstance(self.workflow_type, str) and len(self.workflow_type or []) != 1:
            msg = "`version` numbers the versions of one workflow: name one `workflow_type`"
            raise ValueError(msg)
        return self


class RunFilter(ProjectRunFilter):
    """The Runs page's filters, and the project when the path names none."""

    project: str | None = None  # a project's name

    @model_validator(mode="after")
    def _version_of_one_project(self) -> Self:
        if self.version is not None and self.project is None:
            msg = "`version` numbers the versions of a workflow in one project: name the `project`"
            raise ValueError(msg)
        return self


def filtered[*Ts](query: Select[*Ts], scope: RunFilter) -> Select[*Ts]:
    if scope.project is not None:
        query = query.where(Run.project_id.in_(select(Project.id).where(Project.name == scope.project)))
    equal = {
        Run.outcome: scope.outcome,
        Run.started_by: scope.started_by,
        Run.task_key: scope.task_key,
        Run.workflow_id: scope.workflow_id,
    }
    for column, value in equal.items():
        if value is not None:
            query = query.where(column == value)
    if scope.open is not None:
        query = query.where(Run.status.in_(OPEN_RUN_STATUSES) if scope.open else Run.status.not_in(OPEN_RUN_STATUSES))
    if scope.workflow_type is not None:
        types = [scope.workflow_type] if isinstance(scope.workflow_type, str) else scope.workflow_type
        query = query.where(Run.workflow_type.in_(types))
    if scope.since is not None:
        query = query.where(Run.created_at >= as_utc(scope.since))
    if scope.until is not None:
        query = query.where(Run.created_at < as_utc(scope.until))
    return query.where(*_insights_filters(scope))


def _insights_filters(scope: RunFilter) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = []
    if scope.stage is not None:
        least = scope.attempts if scope.attempts is not None else scope.min_attempts
        most = scope.attempts if scope.attempts is not None else scope.max_attempts
        found.append(attempts_between(scope.stage, least, most))
    if scope.failed_stage is not None:
        found.append(failed_at(scope.failed_stage))
    if scope.needed_person is not None:
        found.append(needed_person() if scope.needed_person else needed_no_person())
    if scope.merge is not None:
        found.append(merged_as(scope.merge))
    if scope.bucket is not None:
        found.append(in_bucket(scope.bucket))
    if any(value is not None for value in (scope.merged_since, scope.merged_until, scope.merged_by)):
        found.append(merged_between(*_bounds(scope.merged_since, scope.merged_until)))
    if scope.merged_by is not None:
        found.append(merged_by(scope.merged_by))
    if scope.ended_since is not None or scope.ended_until is not None:
        found.append(ended_between(*_bounds(scope.ended_since, scope.ended_until)))
    if scope.cost_since is not None or scope.cost_until is not None:
        found.append(cost_between(*_bounds(scope.cost_since, scope.cost_until)))
    return found


def _bounds(since: datetime | None, until: datetime | None) -> tuple[datetime | None, datetime | None]:
    return (as_utc(since) if since is not None else None, as_utc(until) if until is not None else None)


async def _of_version(session: AsyncSession, scope: RunFilter) -> ColumnElement[bool] | None:
    """Match `scope.version`'s runs among those of its project and one workflow (`filtered`); None without a version."""
    if scope.version is None:
        return None
    workflow_type = scope.workflow_type if isinstance(scope.workflow_type, str) else (scope.workflow_type or [""])[0]
    project_id = await session.scalar(select(Project.id).where(Project.name == scope.project))
    if project_id is None:
        return false()
    shapes = await version_shapes(session, project_id, workflow_type)
    return Run.manifest_shape == shapes[scope.version - 1] if scope.version <= len(shapes) else false()


async def matching[*Ts](
    session: AsyncSession, query: Select[*Ts], scope: RunFilter, project_ids: Collection[int] | None
) -> Select[*Ts]:
    """Return `query` with the filters of `scope` but its `status`, over the projects `project_ids` (None: every one)."""
    query = filtered(query, scope)
    if project_ids is not None:
        query = query.where(Run.project_id.in_(project_ids))
    if (version := await _of_version(session, scope)) is not None:
        query = query.where(version)
    return query
