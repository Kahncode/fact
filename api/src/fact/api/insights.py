"""
The Insights numbers (`docs/spec/ui-insights.md`, Insights): cost, time, failures and human blockers.

Both views (a workflow's in `fact.api.insight_workflow`) read the runs created in a window [`from`, `to`) (default:
the 30 days to now) and their steps:

- Change sets merged per day counts the change sets merged in the window instead, by their merge day
  (`fact.api.insight_merges`); cost per day counts the steps that ended in the window, and human actions the
  notifications asking a person that were open during it (`fact.api.insight_days`).
- A run's bucket, whether it needed a person and the stage it failed at are its `RunFacts`
  (`fact.api.run_predicates`), the expressions the Runs list filters by, so a count and its list agree.
- A task is done when one of its runs succeeded and its change set, if it has one, merged; cost per task is the window's
  whole known cost over the tasks done.
- Tokens and the per harness and model breakdown count finished steps, as the stages' cost does
  (`fact.api.insight_usage`).
- Only the columns the numbers use are read (`RUN_COLUMNS`, `STEP_COLUMNS`): a row's others are most of its bytes, and
  reading one raises.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from fact.api.insight_days import action_days, cost_days
from fact.api.insight_merges import merged_days
from fact.api.insight_schemas import DayRuns, Insights, ProjectInsights
from fact.api.insight_stages import per, stage_insights, utc
from fact.api.insight_usage import model_usage, token_totals
from fact.api.run_predicates import Bucket, RunFacts, counts_for, run_facts
from fact.core.enums import ChangeSetState, OutputType, RunOutcome, RunStatus
from fact.core.models import Run, RunOutputRow, Step
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

DEFAULT_DAYS = 30
MAX_DAYS = 366

# what the numbers use of a run (its manifest too, where stages are ordered and labelled) and of a step
RUN_COLUMNS = (
    Run.id,
    Run.task_key,
    Run.status,
    Run.outcome,
    Run.created_at,
    Run.started_at,
    Run.ended_at,
    Run.machine_seconds,
    Run.human_wait_seconds,
    Run.cost_usd,
    Run.cost_unknown_steps,
)
STEP_COLUMNS = (
    Step.run_id,
    Step.stage_id,
    Step.attempt,
    Step.status,
    Step.harness,
    Step.model,
    Step.served_model,
    Step.started_at,
    Step.ended_at,
    Step.wait_seconds,
    Step.tokens_in,
    Step.tokens_out,
    Step.cache_read_tokens,
    Step.cache_write_tokens,
    Step.cost_usd,
)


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


# `DayRuns`' field of each bucket
DAY_FIELDS = {
    Bucket.AUTO_MERGED: "auto_merged",
    Bucket.HUMAN_REVIEW: "human_review",
    Bucket.FAILED: "failed",
    Bucket.OTHER: "other",
}


@dataclass(frozen=True)
class Seen:
    """What the window's runs did: their steps, change set states and facts."""

    runs: Sequence[Run]
    steps: Sequence[Step]
    change_sets: dict[str, str | None]
    facts: dict[str, RunFacts]


async def read_steps(session: AsyncSession, run_ids: Sequence[str]) -> Sequence[Step]:
    """Read the runs' steps with `STEP_COLUMNS` alone."""
    if not run_ids:
        return []
    query = select(Step).options(load_only(*STEP_COLUMNS, raiseload=True)).where(Step.run_id.in_(run_ids))
    return (await session.scalars(query)).all()


async def _change_set_states(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, str | None]:
    """Read the state of each run's first change set, for the runs that have one."""
    if not run_ids:
        return {}
    query = (
        select(RunOutputRow.run_id, RunOutputRow.state)
        .where(RunOutputRow.run_id.in_(run_ids), RunOutputRow.output_type == OutputType.CHANGE_SET)
        .order_by(RunOutputRow.id)
    )
    states: dict[str, str | None] = {}
    for run_id, state in (await session.execute(query)).all():
        states.setdefault(run_id, state)
    return states


async def read_runs(session: AsyncSession, project_id: int | None, window: Window, workflow_type: str | None) -> Seen:
    query = (
        select(Run)
        .options(load_only(*RUN_COLUMNS, Run.manifest, raiseload=True))
        .where(Run.created_at >= window.start, Run.created_at < window.end)
    )
    if project_id is not None:  # a workflow's runs are its project's own; the overview counts its AI edits too
        query = query.where(Run.project_id == project_id if workflow_type is not None else counts_for(project_id))
    if workflow_type is not None:
        query = query.where(Run.workflow_type == workflow_type)
    runs = (await session.scalars(query.order_by(Run.created_at, Run.id))).all()
    ids = [r.id for r in runs]
    steps = await read_steps(session, ids)
    return Seen(runs, steps, await _change_set_states(session, ids), await run_facts(session, ids))


def _done(run: Run, seen: Seen) -> bool:
    merged = seen.change_sets.get(run.id, ChangeSetState.MERGED) == ChangeSetState.MERGED
    return run.outcome == RunOutcome.SUCCEEDED and merged


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def run_days(window: Window, seen: Seen) -> list[DayRuns]:
    counts: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for run in seen.runs:
        counts[utc(run.created_at).date()][DAY_FIELDS[seen.facts[run.id].bucket]] += 1
    return [DayRuns(day=day, **counts.get(day, {})) for day in window.days()]


async def insights(session: AsyncSession, project_id: int | None, window: Window) -> Insights:
    """Count one project's runs in the window, or every project's (`project_id` None)."""
    seen = await read_runs(session, project_id, window, None)
    buckets = [seen.facts[r.id].bucket for r in seen.runs]
    finished = [r for r in seen.runs if r.status == RunStatus.FINISHED]
    tasks_done = len({r.task_key for r in seen.runs if _done(r, seen)})
    cost = sum((Decimal(r.cost_usd) for r in seen.runs), Decimal(0))
    auto_merged = buckets.count(Bucket.AUTO_MERGED)
    return Insights(
        from_=window.start,
        to=window.end,
        runs=len(seen.runs),
        days=run_days(window, seen),
        merged_days=await merged_days(session, window, project_id=project_id, workflow_type=None),
        cost_days=await cost_days(session, window, project_id=project_id),
        action_days=await action_days(session, window, project_id=project_id),
        tasks_done=tasks_done,
        cost_usd=cost,
        cost_unknown_steps=sum(r.cost_unknown_steps for r in seen.runs),
        cost_per_task_usd=per(cost, tasks_done) if tasks_done else None,
        needed_person_share=_share(sum(1 for r in finished if seen.facts[r.id].needed_person), len(finished)),
        auto_merged_share=_share(auto_merged, auto_merged + buckets.count(Bucket.HUMAN_REVIEW)),
        stages=stage_insights(seen.runs, seen.steps, seen.facts),
        tokens=token_totals(seen.steps),
        models=model_usage(seen.steps),
    )


async def project_insights(session: AsyncSession, project: str, project_id: int, window: Window) -> ProjectInsights:
    found = await insights(session, project_id, window)
    return ProjectInsights(**dict(found), project=project)
