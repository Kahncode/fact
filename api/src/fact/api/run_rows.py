"""
A page of the runs list (`GET /api/v1/runs`), its order and what each row shows beyond the run itself.

Its filters are `fact.api.run_filters`, but `status`: a run's stored status, or `paused` for the runs that read so
(`fact.api.run_holds.paused_runs`), which no other open status then lists. Their ids are worked out first, over the
runs asking for a slot or holding one alone, so the rows and their count stay one SQL condition.

Active runs (any status but `finished`) come first, then the newest, unless `sort` asks for the most expensive or the
slowest first; a page is `limit` runs after `offset`, beside how many the filters match. A row adds its task's title
(from the task mirror), the stage it is at while active, whether its task waits on a person, and its change set's PRs, each with the change set's state and,
once merged, how it merged (auto merged or human review, from its change set output).
"""

from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from typing import Any

from fact.api.run_filters import PAUSED, RunFilter, RunSort, matching
from fact.api.run_holds import paused_runs
from fact.api.run_outputs import outputs_by_run
from fact.api.run_predicates import Merge, merge_review
from fact.api.run_schemas import CurrentStage, OutputOut, RunOut, RunPR, RunRow
from fact.api.run_totals import seconds_between
from fact.api.task_needs import needing_you
from fact.api.task_run_waits import manifests
from fact.api.tracker_links import task_url
from fact.core.change_set_data import change_set_prs
from fact.core.enums import OPEN_RUN_STATUSES, ChangeSetState, OutputType, RunStatus, StepStatus
from fact.core.models import Project, Run, Step
from fact.core.pool_pause import RunPause
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

LIST_DEFAULT = 50
LIST_MAX = 200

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


async def _by_status(
    settings: Settings, session: AsyncSession, scope: RunFilter, project_ids: Collection[int] | None
) -> tuple[list[ColumnElement[bool]], dict[str, RunPause] | None]:
    """Return the condition of `scope.status`, and what paused the runs of the scope when it had to be read for it."""
    if scope.status is None:
        return [], None
    if scope.status != PAUSED and scope.status not in OPEN_RUN_STATUSES:
        return [Run.status == scope.status], None
    where = [] if project_ids is None else [Run.project_id.in_(project_ids)]
    if scope.project is not None:
        where.append(Run.project_id.in_(select(Project.id).where(Project.name == scope.project)))
    paused = await paused_runs(settings, session, *where)
    if scope.status == PAUSED:
        return [Run.id.in_(paused)], paused
    return [Run.status == scope.status, Run.id.not_in(paused)], paused


async def list_page(  # noqa: PLR0913, PLR0917 - what a page is asked with
    settings: Settings,
    session: AsyncSession,
    scope: RunFilter,
    limit: int,
    offset: int,
    project_ids: Collection[int] | None = None,
) -> tuple[int, list[RunRow]]:
    """Return how many runs `scope` matches, and a page of them, of the projects `project_ids` only (None: every one)."""
    by_status, paused = await _by_status(settings, session, scope, project_ids)
    counted = (await matching(session, select(Run.id), scope, project_ids)).where(*by_status)
    total = await session.scalar(select(func.count()).select_from(counted.subquery())) or 0
    query = (await matching(session, select(Run, MirroredTask.title), scope, project_ids)).where(*by_status)
    query = query.outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
    order = SORTS[scope.sort or RunSort.NEWEST]
    found = [(run, title) for run, title in await session.execute(query.order_by(*order).offset(offset).limit(limit))]
    going = [run.id for run, _ in found if run.status != RunStatus.FINISHED]
    if paused is None:
        paused = await paused_runs(settings, session, Run.id.in_(going)) if going else {}
    return total, await _rows(session, found, paused)


async def _rows(
    session: AsyncSession, found: Sequence[tuple[Run, str | None]], paused: dict[str, RunPause]
) -> list[RunRow]:
    """Return the runs, each with its task's title, as rows of the list."""
    runs = [run for run, _ in found]
    outputs = await outputs_by_run(session, [r.id for r in runs])
    stages = await current_stages(session, [r.id for r in runs if r.status != RunStatus.FINISHED])
    with_prs = [r.id for r in runs if any(o.output_type == OutputType.CHANGE_SET for o in outputs.get(r.id, []))]
    reviews = await merge_reviews(session, with_prs)
    waiting = await needing_you(session, runs)
    return [
        RunRow(
            **RunOut.model_validate(run).model_dump(exclude={"outputs", "paused"}),
            outputs=outputs.get(run.id, []),
            paused=paused.get(run.id),
            task_title=title,
            task_url=task_url(run.task_key),
            current_stage=stages.get(run.id),
            needs_you=run.id in waiting,
            prs=prs_of(outputs.get(run.id, []), reviews.get(run.id)),
        )
        for run, title in found
    ]


async def current_stages(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, CurrentStage]:
    """Each active run's latest step not finished, else its latest step: where the run is."""
    if not run_ids:
        return {}
    columns = (Step.run_id, Step.stage_id, Step.status, Step.queued_at, Step.started_at)
    rows = (await session.execute(select(*columns).where(Step.run_id.in_(run_ids)))).all()
    floor = datetime.min.replace(tzinfo=UTC)
    latest: dict[str, Any] = {}
    for row in rows:
        key = (row.status != StepStatus.FINISHED, row.started_at or row.queued_at or floor)
        if row.run_id not in latest or key >= latest[row.run_id][0]:
            latest[row.run_id] = (key, row)
    labels = await manifests(session, list(latest))
    found: dict[str, CurrentStage] = {}
    for run_id, (_, row) in latest.items():
        label = next((s.get("label") for s in labels.get(run_id, []) if s.get("id") == row.stage_id), None)
        found[run_id] = CurrentStage(id=row.stage_id, label=label or row.stage_id, status=row.status)
    return found


async def merge_reviews(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, Merge]:
    """Return how each run's change set merged, for those that merged (`fact.api.run_predicates.merge_review`)."""
    if not run_ids:
        return {}
    query = select(Run.id, merge_review()).where(Run.id.in_(run_ids))
    return {run_id: Merge(found) for run_id, found in (await session.execute(query)).all() if found in set(Merge)}


def _change_set_state(state: str | None) -> ChangeSetState | None:
    """Return the change set's state; `PUT /outputs` takes any `state`, so one that is no change set's shows none."""
    return ChangeSetState(state) if state in set(ChangeSetState) else None


def prs_of(outputs: Sequence[OutputOut], review: Merge | None) -> list[RunPR]:
    """Return the PRs of the run's change set, each with its state and how the change set merged."""
    return [
        RunPR(repo=pr.repo, number=pr.number, url=pr.url, state=_change_set_state(out.state), merge_review=review)
        for out in outputs
        if out.output_type == OutputType.CHANGE_SET
        for pr in change_set_prs(out.data)
    ]
