"""
One workflow's Insights (`docs/spec/ui-insights.md`, Workflow dashboard).

Over the window's runs, as the project's (`fact.api.insights`), plus its workflow versions (`fact.api.insight_versions`),
its headline numbers and its time day by day (`fact.api.insight_figures`). With `version`, the headline numbers, the
stages and the manifest count only that version's runs in the window, compared with the previous version's runs in the
window; without it, compared with the previous window of the same length. The days (`time_days`, each stage's `days`)
always count every run that ended in the window, whenever it was created. The graph's edges and moves
(`fact.api.stage_moves`) are one version's: `version`, else the newest run's.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from fact.api.insight_figures import figures, stage_days, time_days
from fact.api.insight_merges import merged_days
from fact.api.insight_schemas import EdgeRuns, Headline, StageDay, StageInsight, StageMove, WorkflowInsights
from fact.api.insight_stages import stage_insights
from fact.api.insight_usage import model_usage, token_totals
from fact.api.insight_versions import History, read_history, version_insights
from fact.api.insights import RUN_COLUMNS, Seen, Window, read_runs, read_steps, run_days
from fact.api.run_predicates import RunFacts, ended_between
from fact.api.run_schemas import ManifestStage
from fact.api.stage_moves import edge_runs, version_moves
from fact.core.models import Run, Step
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only


class UnknownVersionError(LookupError):
    """The workflow has no version of that number."""


@dataclass(frozen=True)
class Slice:
    runs: Sequence[Run]
    steps: Sequence[Step]
    facts: Mapping[str, RunFacts] = field(default_factory=dict)


def _of_version(seen: Seen, history: History, number: int) -> Slice:
    runs = [r for r in seen.runs if history.of_run.get(r.id) == number]
    ids = {r.id for r in runs}
    return Slice(runs, [s for s in seen.steps if s.run_id in ids], seen.facts)


@dataclass(frozen=True)
class _Scope:
    session: AsyncSession
    project_id: int
    workflow_type: str
    window: Window


async def _compared(scope: _Scope, seen: Seen, history: History, version: int | None) -> tuple[Slice, Slice | None]:
    """Return the runs the filtered numbers count, and those they are compared with (None for v1)."""
    if version is None:
        window = scope.window
        earlier = Window(window.start - (window.end - window.start), window.start)
        previous = await read_runs(scope.session, scope.project_id, earlier, scope.workflow_type)
        return Slice(seen.runs, seen.steps, seen.facts), Slice(previous.runs, previous.steps, previous.facts)
    current = _of_version(seen, history, version)
    return current, _of_version(seen, history, version - 1) if version > 1 else None


async def _ended(scope: _Scope) -> Slice:
    """Read the workflow's runs that ended in the window, whenever they were created, and their steps."""
    query = (
        select(Run)
        .options(load_only(*RUN_COLUMNS, raiseload=True))
        .where(
            Run.project_id == scope.project_id,
            Run.workflow_type == scope.workflow_type,
            ended_between(scope.window.start, scope.window.end),
        )
    )
    runs = (await scope.session.scalars(query)).all()
    return Slice(runs, await read_steps(scope.session, [r.id for r in runs]))


def _stages(
    current: Slice, previous: Slice | None, history: History, days: dict[str, list[StageDay]], window: list[date]
) -> list[StageInsight]:
    before = {s.stage_id: s for s in stage_insights(previous.runs, previous.steps, previous.facts)} if previous else {}
    first = history.first_versions()
    empty = [StageDay(day=day, runs=0, seconds=None, cost_usd=None, cost_unknown_runs=0) for day in window]

    def compared(stage: StageInsight) -> StageInsight:
        earlier = before.get(stage.stage_id)
        return stage.model_copy(
            update={
                "first_version": first.get(stage.stage_id),
                "days": days.get(stage.stage_id, empty),
                "previous_machine_seconds_per_run": earlier.machine_seconds_per_run if earlier else None,
                "previous_cost_per_run_usd": earlier.cost_per_run_usd if earlier else None,
            }
        )

    return [compared(stage) for stage in stage_insights(current.runs, current.steps, current.facts)]


def _manifest(history: History, version: int | None) -> list[ManifestStage] | None:
    found = history.latest_manifest if version is None else history.versions[version - 1].manifest
    return [ManifestStage.model_validate(stage) for stage in found] if found else None


@dataclass(frozen=True)
class _Graph:
    version_runs: int
    edges: list[EdgeRuns]
    moves: list[StageMove]


async def _graph(scope: _Scope, seen: Seen, history: History, version: int | None) -> _Graph:
    """Count the drawn version's runs in the window along its edges, and read its moves."""
    number = history.latest if version is None else version
    if number is None:
        return _Graph(0, [], [])
    manifest = history.versions[number - 1].manifest
    drawn = _of_version(seen, history, number)
    ids = [run.id for run in drawn.runs]
    moves = await version_moves(scope.session, scope.project_id, scope.workflow_type, manifest)
    return _Graph(len(ids), edge_runs(ids, drawn.steps, manifest), moves)


async def workflow_insights(  # noqa: PLR0913 - the route's parameters; `version` a keyword
    session: AsyncSession, project: str, project_id: int, workflow_type: str, window: Window, *, version: int | None
) -> WorkflowInsights:
    """Raise `UnknownVersionError` when `version` names no version of the workflow."""
    scope = _Scope(session, project_id, workflow_type, window)
    history = await read_history(session, project_id, workflow_type)
    if version is not None and history.get(version) is None:
        raise UnknownVersionError(version)
    seen = await read_runs(session, project_id, window, workflow_type)
    current, previous = await _compared(scope, seen, history, version)
    ended, days = await _ended(scope), window.days()
    headline, graph = figures(current.runs, current.steps), await _graph(scope, seen, history, version)
    return WorkflowInsights(
        from_=window.start,
        to=window.end,
        project=project,
        workflow_type=workflow_type,
        runs=len(seen.runs),
        days=run_days(window, seen),
        merged_days=await merged_days(session, window, project_id=project_id, workflow_type=workflow_type),
        stages=_stages(current, previous, history, stage_days(days, ended.runs, ended.steps), days),
        tokens=token_totals(seen.steps),
        models=model_usage(seen.steps),
        headline=Headline(**dict(headline), previous=figures(previous.runs, previous.steps) if previous else None),
        time_days=time_days(days, ended.runs),
        versions=version_insights(history, seen.runs, seen.steps),
        manifest=_manifest(history, version),
        version_runs=graph.version_runs,
        edges=graph.edges,
        moves=graph.moves,
    )
