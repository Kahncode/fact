"""
The Insights numbers (`docs/spec/ui-insights.md`, Insights): cost, time, failures and human blockers of a project.

Both views (a workflow's in `fact.api.insight_workflow`) answer for a period of full UTC days ending yesterday, and
count the runs created in it. They read no run: `fact.api.day_summaries` computes the days that need it and stores them,
and the numbers add up what is stored (`fact.api.day_figures`).

- A run's bucket, whether it needed a person and the stage it failed at are its `RunFacts`
  (`fact.api.run_predicates`), the expressions the Runs list filters by, so a count and its list agree.
- A task is done when one of its runs succeeded and its change set, if it has one, merged; it counts once in a period,
  however many of its runs did it. Cost per task is the period's whole known cost over the tasks done.
- Human actions are notifications, counted on the day they were opened or resolved (`fact.api.insight_actions`).
"""

from collections.abc import Iterable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

from fact.api.day_figures import DaySums, Summary
from fact.api.day_summaries import ensure_days, read_actions, read_sums
from fact.api.insight_periods import Period
from fact.api.insight_schemas import DayCost, DayMerges, DayRuns, ProjectInsights
from fact.api.insight_stages import per, stage_insights
from fact.api.insight_usage import add_models, add_tokens
from fact.core.models import Project
from sqlalchemy.ext.asyncio import AsyncSession


def _by_day(days: Iterable[date], summaries: Iterable[Summary]) -> dict[date, list[DaySums]]:
    found: dict[date, list[DaySums]] = {day: [] for day in days}
    for summary in summaries:
        found[summary.day].append(summary.sums)
    return found


def run_days(days: Sequence[date], summaries: Iterable[Summary]) -> list[DayRuns]:
    return [
        DayRuns(
            day=day,
            auto_merged=sum(s.auto_merged for s in sums),
            human_review=sum(s.human_review for s in sums),
            failed=sum(s.failed for s in sums),
            other=sum(s.other for s in sums),
        )
        for day, sums in _by_day(days, summaries).items()
    ]


def merged_days(days: Sequence[date], summaries: Iterable[Summary]) -> list[DayMerges]:
    return [
        DayMerges(
            day=day,
            no_person=sum(s.merged_no_person for s in sums),
            needed_person=sum(s.merged_needed_person for s in sums),
        )
        for day, sums in _by_day(days, summaries).items()
    ]


def _cost_days(days: Sequence[date], summaries: Iterable[Summary]) -> list[DayCost]:
    return [
        DayCost(
            day=day,
            cost_usd=sum((s.cost_usd for s in sums), Decimal(0)),
            cost_unknown_steps=sum(s.cost_unknown_steps for s in sums),
            runs=sum(s.costed_runs for s in sums),
        )
        for day, sums in _by_day(days, summaries).items()
    ]


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def has_no_full_day(project: Project, summaries: Sequence[Summary], now: datetime) -> bool:
    """Say whether the project was added today, so none of its days is over (a run copied from before counts)."""
    return not summaries and project.created_at.date() >= now.astimezone(UTC).date()


async def project_insights(session: AsyncSession, project: Project, days: int, now: datetime) -> ProjectInsights:
    """Count the project's runs created in its last `days` full days."""
    period = Period.until_yesterday(days, now)
    await ensure_days(session, project.id, period, now)
    summaries, every_day = await read_sums(session, project.id, period), period.days()
    sums = [s.sums for s in summaries]
    tasks_done = len({key for s in sums for key in s.done_tasks})
    cost = sum((s.cost_usd for s in sums), Decimal(0))
    auto_merged = sum(s.auto_merged for s in sums)
    return ProjectInsights(
        project=project.name,
        first_day=period.first,
        last_day=period.last,
        no_full_day_yet=has_no_full_day(project, summaries, now),
        runs=sum(s.runs for s in sums),
        days=run_days(every_day, summaries),
        merged_days=merged_days(every_day, summaries),
        cost_days=_cost_days(every_day, summaries),
        action_days=await read_actions(session, project.id, period),
        tasks_done=tasks_done,
        cost_usd=cost,
        cost_unknown_steps=sum(s.cost_unknown_steps for s in sums),
        cost_per_task_usd=per(cost, tasks_done) if tasks_done else None,
        needed_person_share=_share(sum(s.needed_person for s in sums), sum(s.finished for s in sums)),
        auto_merged_share=_share(auto_merged, auto_merged + sum(s.human_review for s in sums)),
        stages=stage_insights(summaries),
        tokens=add_tokens(stage.tokens for s in sums for stage in s.stages),
        models=add_models(model for s in sums for model in s.models),
    )
