"""
One workflow's Insights (`docs/spec/ui-insights.md`, Workflow dashboard).

From the workflow's day summaries, as the project's numbers (`fact.api.insights`), plus its workflow versions
(`fact.api.insight_versions`), its headline numbers and its time day by day (`fact.api.insight_figures`). With `version`,
the headline numbers, the stages and the manifest count only that version's runs in the period, compared with the
previous version's runs in the period; without it, compared with the previous period. The days (`time_days`, each
stage's `days`) always count every version's finished runs. The graph's edges and moves (`fact.api.stage_moves`) are one
version's: `version`, else the newest run's.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, datetime

from fact.api.day_figures import ValuedSummary
from fact.api.day_summaries import ensure_days, read_moves, read_values
from fact.api.insight_figures import figures, stage_days, time_days
from fact.api.insight_periods import Period
from fact.api.insight_schemas import EdgeRuns, Headline, StageInsight, StageMove, WorkflowInsights
from fact.api.insight_stages import stage_insights
from fact.api.insight_usage import add_models, add_tokens
from fact.api.insight_versions import History, Version, read_history, version_insights
from fact.api.insights import has_no_full_day, merged_days, run_days
from fact.api.run_schemas import ManifestStage
from fact.core.models import Project
from sqlalchemy.ext.asyncio import AsyncSession


class UnknownVersionError(LookupError):
    """The workflow has no version of that number."""


def _of(version: Version | None, summaries: Iterable[ValuedSummary]) -> list[ValuedSummary]:
    return [s for s in summaries if version is not None and s.shape == version.shape]


def _stages(
    current: Sequence[ValuedSummary],
    previous: Sequence[ValuedSummary] | None,
    history: History,
    days: Sequence[date],
    every: Sequence[ValuedSummary],
) -> list[StageInsight]:
    """Return the stages of `current`, compared with `previous`; their days count `every` summary of the period."""
    before = {s.stage_id: s for s in stage_insights(previous or [])}
    first = history.first_versions()

    def compared(stage: StageInsight) -> StageInsight:
        earlier = before.get(stage.stage_id)
        return stage.model_copy(
            update={
                "first_version": first.get(stage.stage_id),
                "days": stage_days(stage.stage_id, days, every),
                "previous_machine_seconds_per_run": earlier.machine_seconds_per_run if earlier else None,
                "previous_cost_per_run_usd": earlier.cost_per_run_usd if earlier else None,
            }
        )

    return [compared(stage) for stage in stage_insights(current)]


def _edges(summaries: Iterable[ValuedSummary]) -> list[EdgeRuns]:
    counts: Counter[tuple[str, str]] = Counter()
    for summary in summaries:
        for edge in summary.sums.edges:
            counts[edge.source, edge.target] += edge.runs
    return [EdgeRuns(source=source, target=target, runs=n) for (source, target), n in sorted(counts.items())]


async def _moves(session: AsyncSession, project: Project, workflow_type: str, drawn: Version | None) -> list[StageMove]:
    return await read_moves(session, project.id, workflow_type, drawn.shape) if drawn else []


async def workflow_insights(  # noqa: PLR0913 - the route's parameters; `version` a keyword
    session: AsyncSession, project: Project, workflow_type: str, days: int, now: datetime, *, version: int | None
) -> WorkflowInsights:
    """Raise `UnknownVersionError` when `version` names no version of the workflow with a run before today."""
    period = Period.until_yesterday(days, now)
    history = await read_history(session, project.id, workflow_type, period.end)
    picked = None if version is None else history.get(version)
    if version is not None and picked is None:
        raise UnknownVersionError(version)
    await ensure_days(session, project.id, period, now)
    every = current = await read_values(session, project.id, workflow_type, period)
    previous: list[ValuedSummary] | None
    if picked is None:
        await ensure_days(session, project.id, period.previous(), now)
        previous = await read_values(session, project.id, workflow_type, period.previous())
    else:
        current = _of(picked, every)
        previous = _of(history.get(picked.number - 1), every) if picked.number > 1 else None
    drawn, every_day = picked or history.newest, period.days()
    return WorkflowInsights(
        first_day=period.first,
        last_day=period.last,
        no_full_day_yet=has_no_full_day(project, every, now),
        project=project.name,
        workflow_type=workflow_type,
        runs=sum(s.sums.runs for s in every),
        days=run_days(every_day, every),
        merged_days=merged_days(every_day, every),
        stages=_stages(current, previous, history, every_day, every),
        tokens=add_tokens(stage.tokens for s in every for stage in s.sums.stages),
        models=add_models(model for s in every for model in s.sums.models),
        headline=Headline(**dict(figures(current)), previous=None if previous is None else figures(previous)),
        time_days=time_days(every_day, every),
        versions=version_insights(history, every),
        manifest=[ManifestStage.model_validate(stage) for stage in drawn.manifest] if drawn else None,
        edges=_edges(_of(drawn, every)),
        moves=await _moves(session, project, workflow_type, drawn),
    )
