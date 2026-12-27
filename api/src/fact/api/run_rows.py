"""
The runs list (`GET /api/v1/runs`): its filters, its order and what each row shows beyond the run itself.

Active runs (any status but `finished`) come first, then the newest, unless `sort` asks for the most expensive or the
slowest first; a page is `limit` runs after `offset`, and `count_rows` counts every run the filters match. A row adds
its task's title (from the task mirror), the stage it is at while active, and its change set's PRs, each with the
change set's state and, once merged, how it merged (auto merged or human review, from its change set output).

The filters Insights links to (`version`, `stage`, attempts, `failed_stage`, `needed_person`, `merge`, `bucket`,
`merged_since`, `merged_until` and `merged_by` for the change sets merged per day, `ended_since` and `ended_until` for
how long a run takes and what a run costs, `cost_since` and `cost_until` for cost per day) are the
expressions Insights counts with (`fact.api.run_predicates`); a version is a workflow version as Insights numbers it
(`fact.api.insight_versions`).
"""

from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Self

from fact.api.insight_versions import read_history
from fact.api.routers.run_outputs import outputs_by_run
from fact.api.run_predicates import (
    Bucket,
    Merge,
    MergedBy,
    attempts_between,
    cost_between,
    ended_between,
    failed_at,
    in_bucket,
    merge_review,
    merged_as,
    merged_between,
    merged_by,
    needed_no_person,
    needed_person,
)
from fact.api.run_schemas import CurrentStage, OutputOut, RunOut, RunPR, RunRow
from fact.api.run_totals import seconds_between
from fact.api.task_run_waits import manifests
from fact.api.tracker_links import task_url
from fact.core.enums import ChangeSetState, OutputType, RunOutcome, RunStatus, StartedBy, StepStatus
from fact.core.models import Project, Run, Step
from fact.core.task_mirror_models import MirroredTask
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import ColumnElement, Select, case, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession

LIST_DEFAULT = 50
LIST_MAX = 200


class RunSort(StrEnum):
    NEWEST = "newest"  # active runs first, then the newest
    COST = "cost"  # the most expensive first
    DURATION = "duration"  # the longest first (`ended_at - started_at`), runs not ended last


class ProjectRunFilter(BaseModel):
    """The Runs page's filters (`docs/spec/ui-runs.md`, Runs: Runs); all are ANDed."""

    status: str | None = None  # a `RunStatus`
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


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


def filtered[*Ts](query: Select[*Ts], scope: RunFilter) -> Select[*Ts]:
    if scope.project is not None:
        query = query.where(Run.project_id.in_(select(Project.id).where(Project.name == scope.project)))
    equal = {
        Run.status: scope.status,
        Run.outcome: scope.outcome,
        Run.started_by: scope.started_by,
        Run.task_key: scope.task_key,
        Run.workflow_id: scope.workflow_id,
    }
    for column, value in equal.items():
        if value is not None:
            query = query.where(column == value)
    if scope.workflow_type is not None:
        types = [scope.workflow_type] if isinstance(scope.workflow_type, str) else scope.workflow_type
        query = query.where(Run.workflow_type.in_(types))
    if scope.since is not None:
        query = query.where(Run.created_at >= _utc(scope.since))
    if scope.until is not None:
        query = query.where(Run.created_at < _utc(scope.until))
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
    return (_utc(since) if since is not None else None, _utc(until) if until is not None else None)


async def _of_version(session: AsyncSession, scope: RunFilter) -> ColumnElement[bool] | None:
    """Return the runs of `scope.version` of its one workflow in its project; None without a version."""
    if scope.version is None:
        return None
    workflow_type = scope.workflow_type if isinstance(scope.workflow_type, str) else (scope.workflow_type or [""])[0]
    project_id = await session.scalar(select(Project.id).where(Project.name == scope.project))
    if project_id is None:
        return false()
    history = await read_history(session, project_id, workflow_type)
    return Run.id.in_([run_id for run_id, number in history.of_run.items() if number == scope.version])


async def _matching[*Ts](
    session: AsyncSession, query: Select[*Ts], scope: RunFilter, project_ids: Collection[int] | None
) -> Select[*Ts]:
    query = filtered(query, scope)
    if project_ids is not None:
        query = query.where(Run.project_id.in_(project_ids))
    if (version := await _of_version(session, scope)) is not None:
        query = query.where(version)
    return query


ORDER = (case((Run.status == RunStatus.FINISHED, 1), else_=0), Run.created_at.desc(), Run.id)
SORTS = {
    RunSort.NEWEST: ORDER,
    RunSort.COST: (Run.cost_usd.desc(), Run.created_at.desc(), Run.id),
    RunSort.DURATION: (
        seconds_between(Run.started_at, Run.ended_at).desc().nulls_last(),
        Run.created_at.desc(),
        Run.id,
    ),
}


async def count_rows(session: AsyncSession, scope: RunFilter, project_ids: Collection[int] | None = None) -> int:
    """Count every run `scope` matches, of the projects `project_ids` only (None: every project)."""
    query = await _matching(session, select(Run.id), scope, project_ids)
    return await session.scalar(select(func.count()).select_from(query.subquery())) or 0


async def list_rows(
    session: AsyncSession, scope: RunFilter, limit: int, offset: int, project_ids: Collection[int] | None = None
) -> list[RunRow]:
    """Return a page of the runs `scope` matches, of the projects `project_ids` only (None: every project)."""
    query = await _matching(session, select(Run, MirroredTask.title), scope, project_ids)
    query = query.outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
    order = SORTS[scope.sort or RunSort.NEWEST]
    found = (await session.execute(query.order_by(*order).offset(offset).limit(limit))).all()
    runs = [run for run, _ in found]
    outputs = await outputs_by_run(session, [r.id for r in runs])
    stages = await _current_stages(session, [r for r in runs if r.status != RunStatus.FINISHED])
    with_prs = [r.id for r in runs if any(o.output_type == OutputType.CHANGE_SET for o in outputs.get(r.id, []))]
    reviews = await merge_reviews(session, with_prs)
    return [
        RunRow(
            **RunOut.model_validate(run).model_dump(exclude={"outputs"}),
            outputs=outputs.get(run.id, []),
            task_title=title,
            task_url=task_url(run.task_key),
            current_stage=stages.get(run.id),
            prs=prs_of(outputs.get(run.id, []), reviews.get(run.id)),
        )
        for run, title in found
    ]


async def _current_stages(session: AsyncSession, runs: Sequence[Run]) -> dict[str, CurrentStage]:
    """Each active run's latest step not finished, else its latest step: where the run is."""
    if not runs:
        return {}
    columns = (Step.run_id, Step.stage_id, Step.status, Step.queued_at, Step.started_at)
    rows = (await session.execute(select(*columns).where(Step.run_id.in_([r.id for r in runs])))).all()
    floor = datetime.min.replace(tzinfo=UTC)
    latest: dict[str, Any] = {}
    for row in rows:
        key = (row.status != StepStatus.FINISHED, _utc(row.started_at or row.queued_at or floor))
        if row.run_id not in latest or key >= latest[row.run_id][0]:
            latest[row.run_id] = (key, row)
    labels = await manifests(session, list(latest))
    found: dict[str, CurrentStage] = {}
    for run in runs:
        if run.id not in latest:
            continue
        row = latest[run.id][1]
        label = next((s.get("label") for s in labels.get(run.id, []) if s.get("id") == row.stage_id), None)
        found[run.id] = CurrentStage(id=row.stage_id, label=label or row.stage_id, status=row.status)
    return found


async def merge_reviews(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, Merge]:
    """Return how each run's change set merged, for those that merged (`fact.api.run_predicates.merge_review`)."""
    if not run_ids:
        return {}
    query = select(Run.id, merge_review()).where(Run.id.in_(run_ids))
    return {run_id: Merge(found) for run_id, found in (await session.execute(query)).all() if found in set(Merge)}


class _PR(BaseModel):
    repo: str
    number: int
    url: str


class _ChangeSetData(BaseModel):
    prs: list[_PR] = Field(default_factory=list)


def _change_set_prs(data: object) -> list[_PR]:
    """Return the PRs a change set's `data` lists; `PUT /outputs` takes any `data`, so a malformed one shows none."""
    try:
        return _ChangeSetData.model_validate(data).prs
    except ValidationError:
        return []


def _change_set_state(state: str | None) -> ChangeSetState | None:
    """Return the change set's state; `PUT /outputs` takes any `state`, so one that is no change set's shows none."""
    return ChangeSetState(state) if state in set(ChangeSetState) else None


def prs_of(outputs: Sequence[OutputOut], review: Merge | None) -> list[RunPR]:
    """Return the PRs of the run's change set, each with its state and how the change set merged."""
    return [
        RunPR(repo=pr.repo, number=pr.number, url=pr.url, state=_change_set_state(out.state), merge_review=review)
        for out in outputs
        if out.output_type == OutputType.CHANGE_SET
        for pr in _change_set_prs(out.data)
    ]
