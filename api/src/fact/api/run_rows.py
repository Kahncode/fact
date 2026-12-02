"""
The runs list (`GET /api/v1/runs`): its filters, its order and what each row shows beyond the run itself.

Active runs (any status but `finished`) come first, then the newest; a page is `limit` runs after `offset`. A row adds
its task's title (from the task mirror), the stage it is at while active, and its change set's PRs, each with the
change set's state and the classification label classify put on it.
"""

from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from typing import Any

from fact.api.routers.run_outputs import outputs_by_run
from fact.api.run_schemas import CurrentStage, OutputOut, RunOut, RunPR, RunRow
from fact.api.tracker_links import task_url
from fact.core.enums import OutputType, RunOutcome, RunStatus, StartedBy, StepExecutor, StepStatus
from fact.core.github.labels import AUTO_MERGE_LABEL, NEEDS_REVIEW_LABEL
from fact.core.models import MirroredTask, Project, Run, Step
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import Select, case, select
from sqlalchemy.ext.asyncio import AsyncSession

LIST_DEFAULT = 50
LIST_MAX = 200
ROUTE_LABELS = {"auto_merge": AUTO_MERGE_LABEL, "human_review": NEEDS_REVIEW_LABEL}


class ProjectRunFilter(BaseModel):
    """The Runs page's filters (`docs/spec/11-ui-and-notifications.md`, Pages, refined: Runs); all are ANDed."""

    status: str | None = None  # a `RunStatus`
    outcome: RunOutcome | None = None
    started_by: StartedBy | None = None
    # one value or several (`?workflow_type=a&workflow_type=b`), matching any; `str` keeps the published type
    workflow_type: str | list[str] | None = None
    task_key: str | None = None  # one task's runs
    workflow_id: str | None = None
    since: datetime | None = None  # created at or after
    until: datetime | None = None  # created before


class RunFilter(ProjectRunFilter):
    """The Runs page's filters, and the project when the path names none."""

    project: str | None = None  # a project's name


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


def filtered(query: Select[Any], scope: RunFilter) -> Select[Any]:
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
    return query


ORDER = (case((Run.status == RunStatus.FINISHED, 1), else_=0), Run.created_at.desc(), Run.id)


async def list_rows(
    session: AsyncSession, scope: RunFilter, limit: int, offset: int, project_ids: Collection[int] | None = None
) -> list[RunRow]:
    """Return a page of the runs `scope` matches, of the projects `project_ids` only (None: every project)."""
    query = filtered(select(Run, MirroredTask.title), scope).outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
    if project_ids is not None:
        query = query.where(Run.project_id.in_(project_ids))
    found = (await session.execute(query.order_by(*ORDER).offset(offset).limit(limit))).all()
    runs = [run for run, _ in found]
    outputs = await outputs_by_run(session, [r.id for r in runs])
    stages = await _current_stages(session, [r for r in runs if r.status != RunStatus.FINISHED])
    with_prs = [r.id for r in runs if any(o.output_type == OutputType.CHANGE_SET for o in outputs.get(r.id, []))]
    labels = await classification_labels(session, with_prs)
    return [
        RunRow(
            **RunOut.model_validate(run).model_dump(exclude={"outputs"}),
            outputs=outputs.get(run.id, []),
            task_title=title,
            task_url=task_url(run.task_key),
            current_stage=stages.get(run.id),
            prs=prs_of(outputs.get(run.id, []), labels.get(run.id)),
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
    found: dict[str, CurrentStage] = {}
    for run in runs:
        if run.id not in latest:
            continue
        row = latest[run.id][1]
        label = next((s.get("label") for s in run.manifest or [] if s.get("id") == row.stage_id), None)
        found[run.id] = CurrentStage(id=row.stage_id, label=label or row.stage_id, status=row.status)
    return found


async def classification_labels(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, str]:
    """Return the label classify last put on each run's PRs, from the latest labeling step's `classification`."""
    if not run_ids:
        return {}
    query = (
        select(Step.run_id, Step.outputs)
        .where(Step.run_id.in_(run_ids), Step.executor == StepExecutor.GITHUB, Step.outputs.is_not(None))
        .order_by(Step.ended_at, Step.attempt)
    )
    found: dict[str, str] = {}
    for run_id, outputs in (await session.execute(query)).all():
        classification = outputs.get("classification") if isinstance(outputs, dict) else None
        route = classification.get("route") if isinstance(classification, dict) else None
        if route in ROUTE_LABELS:
            found[run_id] = ROUTE_LABELS[route]
    return found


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


def prs_of(outputs: Sequence[OutputOut], label: str | None) -> list[RunPR]:
    """Return the PRs of the run's change set, each with its state and the classification label."""
    return [
        RunPR(repo=pr.repo, number=pr.number, url=pr.url, state=out.state, label=label)
        for out in outputs
        if out.output_type == OutputType.CHANGE_SET
        for pr in _change_set_prs(out.data)
    ]
