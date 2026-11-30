"""
The Insights numbers (`docs/spec/11-ui-and-notifications.md`, Insights): cost, time, failures and human blockers.

Both views read the runs created in a window [`from`, `to`) (default: the 30 days to now) and their steps:

- PRs merged per day count the change sets merged in the window instead, by their merge day
  (`fact.api.insight_merges`); cost per day counts the steps that ended in the window, and human actions the
  notifications asking a person that were open during it (`fact.api.insight_days`).
- A run's bucket: its change set merged with `fact:auto-merge` (merged by fact), merged otherwise (merged after
  review), outcome `failed` or `needs_human` (failed), anything else (other, runs still going included).
- A task is done when one of its runs succeeded and its change set, if it has one, merged; cost per task is the window's
  whole known cost over the tasks done.
- Tokens and the per harness and model breakdown count finished steps, as the stages' cost does
  (`fact.api.insight_usage`).
- A finished run needed a person when it has a finished `gate` step (a gate answered, on the task or through the API,
  `approve_plan` included), someone touched it (an instruction, a stop: `human_touches`), it ended `stopped`, or its PRs
  were labelled `fact:needs-review`.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fact.api.insight_days import action_days, cost_days
from fact.api.insight_merges import merged_days
from fact.api.insight_schemas import DayRuns, Insights, ProjectInsights, WorkflowInsights
from fact.api.insight_stages import FAILED, build_insights, per, stage_insights
from fact.api.insight_usage import model_usage, token_totals
from fact.api.routers.run_outputs import outputs_by_run
from fact.api.run_rows import classification_labels
from fact.api.run_schemas import ManifestStage
from fact.core.enums import ChangeSetState, OutputKind, RunOutcome, RunStatus, StepKind, StepStatus
from fact.core.github.labels import AUTO_MERGE_LABEL, NEEDS_REVIEW_LABEL
from fact.core.models import Run, Step
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_DAYS = 30
MAX_DAYS = 366


def utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @classmethod
    def of(cls, start: datetime | None, end: datetime | None, now: datetime) -> Window:
        """Return the window asked for; raise ValueError when it is empty or longer than `MAX_DAYS`."""
        end = utc(end) if end is not None else now
        start = utc(start) if start is not None else end - timedelta(days=DEFAULT_DAYS)
        if start >= end:
            msg = "`from` must be before `to`"
            raise ValueError(msg)
        if end - start > timedelta(days=MAX_DAYS):
            msg = f"The window is longer than {MAX_DAYS} days"
            raise ValueError(msg)
        return cls(start, end)

    def days(self) -> list[date]:
        first, last = self.start.date(), (self.end - timedelta(microseconds=1)).date()
        return [first + timedelta(days=n) for n in range((last - first).days + 1)]


@dataclass(frozen=True)
class _Seen:
    """What the window's runs did: their steps, change set states and classification labels."""

    runs: Sequence[Run]
    steps: Sequence[Step]
    change_sets: dict[str, str | None]
    labels: dict[str, str]
    gated: frozenset[str]  # runs with a finished `gate` step: a person answered it


async def _read(session: AsyncSession, project_id: int | None, window: Window, workflow_type: str | None) -> _Seen:
    query = select(Run).where(Run.created_at >= window.start, Run.created_at < window.end)
    if project_id is not None:
        query = query.where(Run.project_id == project_id)
    if workflow_type is not None:
        query = query.where(Run.workflow_type == workflow_type)
    runs = (await session.scalars(query.order_by(Run.created_at, Run.id))).all()
    ids = [r.id for r in runs]
    steps = (await session.scalars(select(Step).where(Step.run_id.in_(ids)))).all() if ids else []
    outputs = await outputs_by_run(session, ids)
    change_sets = {
        run_id: next(o.state for o in found if o.kind == OutputKind.CHANGE_SET)
        for run_id, found in outputs.items()
        if any(o.kind == OutputKind.CHANGE_SET for o in found)
    }
    gated = frozenset(s.run_id for s in steps if s.kind == StepKind.GATE and s.status == StepStatus.FINISHED)
    return _Seen(runs, steps, change_sets, await classification_labels(session, list(change_sets)), gated)


def _bucket(run: Run, seen: _Seen) -> str:
    if seen.change_sets.get(run.id) == ChangeSetState.MERGED:
        return "merged_by_fact" if seen.labels.get(run.id) == AUTO_MERGE_LABEL else "merged_after_review"
    return "failed" if run.outcome in FAILED else "other"


def _done(run: Run, seen: _Seen) -> bool:
    merged = seen.change_sets.get(run.id, ChangeSetState.MERGED) == ChangeSetState.MERGED
    return run.outcome == RunOutcome.SUCCEEDED and merged


def _needed_person(run: Run, seen: _Seen) -> bool:
    reviewed = seen.labels.get(run.id) == NEEDS_REVIEW_LABEL
    return run.id in seen.gated or run.human_touches > 0 or run.outcome == RunOutcome.STOPPED or reviewed


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _days(window: Window, seen: _Seen) -> list[DayRuns]:
    counts: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for run in seen.runs:
        counts[utc(run.created_at).date()][_bucket(run, seen)] += 1
    return [DayRuns(day=day, **counts.get(day, {})) for day in window.days()]


async def insights(session: AsyncSession, project_id: int | None, window: Window) -> Insights:
    """Count one project's runs in the window, or every project's (`project_id` None)."""
    seen = await _read(session, project_id, window, None)
    buckets = [_bucket(r, seen) for r in seen.runs]
    finished = [r for r in seen.runs if r.status == RunStatus.FINISHED]
    tasks_done = len({r.task_key for r in seen.runs if _done(r, seen)})
    cost = sum((Decimal(r.cost_usd) for r in seen.runs), Decimal(0))
    merged_by_fact = buckets.count("merged_by_fact")
    return Insights(
        from_=window.start,
        to=window.end,
        runs=len(seen.runs),
        days=_days(window, seen),
        merged_days=await merged_days(session, window, project_id=project_id, workflow_type=None),
        cost_days=await cost_days(session, window, project_id=project_id),
        action_days=await action_days(session, window, project_id=project_id),
        tasks_done=tasks_done,
        cost_usd=cost,
        cost_unknown_steps=sum(r.cost_unknown_steps for r in seen.runs),
        cost_per_task_usd=per(cost, tasks_done) if tasks_done else None,
        needed_person_share=_share(sum(1 for r in finished if _needed_person(r, seen)), len(finished)),
        auto_merged_share=_share(merged_by_fact, merged_by_fact + buckets.count("merged_after_review")),
        stages=stage_insights(seen.runs, seen.steps),
        tokens=token_totals(seen.steps),
        models=model_usage(seen.steps),
    )


async def project_insights(session: AsyncSession, project: str, project_id: int, window: Window) -> ProjectInsights:
    found = await insights(session, project_id, window)
    return ProjectInsights(**dict(found), project=project)


async def workflow_insights(
    session: AsyncSession, project: str, project_id: int, workflow_type: str, window: Window
) -> WorkflowInsights:
    seen = await _read(session, project_id, window, workflow_type)
    return WorkflowInsights(
        from_=window.start,
        to=window.end,
        project=project,
        workflow_type=workflow_type,
        runs=len(seen.runs),
        days=_days(window, seen),
        merged_days=await merged_days(session, window, project_id=project_id, workflow_type=workflow_type),
        stages=stage_insights(seen.runs, seen.steps),
        tokens=token_totals(seen.steps),
        models=model_usage(seen.steps),
        builds=build_insights(seen.runs),
        manifest=await _latest_manifest(session, project_id, workflow_type),
    )


async def _latest_manifest(session: AsyncSession, project_id: int, workflow_type: str) -> list[ManifestStage] | None:
    query = (
        select(Run.manifest)
        .where(Run.project_id == project_id, Run.workflow_type == workflow_type, Run.manifest.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    manifest = await session.scalar(query)
    return [ManifestStage.model_validate(stage) for stage in manifest] if manifest else None
