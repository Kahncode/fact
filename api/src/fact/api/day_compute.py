"""
Computes days of a project from the runs created in them (`docs/spec/ui-insights.md`, Computed once, up to yesterday).

Only the columns the numbers use are read (`RUN_COLUMNS`, `STEP_COLUMNS`): a row's others are most of its bytes, and
reading one raises. A run's recorded stages are large too: only the newest run's of each summary are read.
`fact.api.day_summaries` asks for a few days at a time and stores them.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from fact.api.day_figures import DaySums, RunValue, RunValues, StageName
from fact.api.day_stages import stage_sums, stage_values
from fact.api.insight_actions import action_days
from fact.api.insight_periods import Period
from fact.api.insight_schemas import DayActions
from fact.api.insight_usage import finished_steps, model_usage
from fact.api.run_predicates import Bucket, RunFacts, run_facts
from fact.api.stage_moves import edge_runs
from fact.api.unknown_costs import has_unknown_cost
from fact.core.enums import ChangeSetState, OutputType, RunOutcome, RunStatus
from fact.core.models import Run, RunOutputRow, Step
from fact.core.stage_manifest_models import Manifest
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

SUCCEEDED = (RunOutcome.SUCCEEDED, RunOutcome.NOTHING_TO_DO)

RUN_COLUMNS = (
    Run.id,
    Run.workflow_type,
    Run.manifest_shape,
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
class ComputedVersion:
    """A day's runs of one workflow and version."""

    workflow_type: str
    shape: str
    manifest: Manifest  # its newest run's; empty when that run recorded none
    sums: DaySums
    values: RunValues


@dataclass(frozen=True)
class ComputedDay:
    day: date
    settled: bool  # all its runs ended and none has a change set still open
    actions: DayActions
    versions: list[ComputedVersion]


@dataclass(frozen=True)
class _Read:
    """What was read of the runs created in some days."""

    runs: Sequence[Run] = ()
    steps: dict[str, list[Step]] = field(default_factory=dict)  # by run id, as the two below
    change_sets: dict[str, list[str | None]] = field(default_factory=dict)  # their states, the first one's first
    facts: dict[str, RunFacts] = field(default_factory=dict)


async def _read(session: AsyncSession, scope: Sequence[ColumnElement[bool]]) -> _Read:
    # the runs first: whether a run ended is then never newer than what is read of it
    query = select(Run).options(load_only(*RUN_COLUMNS, raiseload=True)).where(*scope)
    runs = (await session.scalars(query.order_by(Run.created_at, Run.id))).all()
    if not runs:
        return _Read()
    outputs = (
        select(RunOutputRow.run_id, RunOutputRow.state)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(*scope, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .order_by(RunOutputRow.id)
    )
    change_sets: dict[str, list[str | None]] = defaultdict(list)
    for run_id, state in (await session.execute(outputs)).all():
        change_sets[run_id].append(state)
    found = select(Step).options(load_only(*STEP_COLUMNS, raiseload=True)).join(Run, Run.id == Step.run_id)
    steps: dict[str, list[Step]] = defaultdict(list)
    for step in await session.scalars(found.where(*scope)):
        steps[step.run_id].append(step)
    return _Read(runs, steps, change_sets, await run_facts(session, *scope))


def _is_open(run: Run, read: _Read) -> bool:
    return run.status != RunStatus.FINISHED or ChangeSetState.OPEN in read.change_sets.get(run.id, [])


def _did_its_task(run: Run, read: _Read) -> bool:
    """Say whether the run succeeded and its change set, if it has one, merged."""
    change_sets = read.change_sets.get(run.id)
    merged = not change_sets or change_sets[0] == ChangeSetState.MERGED
    return run.outcome == RunOutcome.SUCCEEDED and merged


def _cost(runs: Sequence[Run]) -> Decimal:
    return sum((Decimal(r.cost_usd) for r in runs), Decimal(0))


def _costed(steps: Sequence[Step]) -> bool:
    return any(s.cost_usd is not None or has_unknown_cost(s) for s in finished_steps(steps))


def _sums(runs: Sequence[Run], read: _Read, manifest: Manifest) -> DaySums:
    facts = [read.facts[r.id] for r in runs]
    steps = [s for r in runs for s in read.steps.get(r.id, [])]
    finished = [r for r in runs if r.status == RunStatus.FINISHED]
    known = [r for r in finished if r.cost_unknown_steps == 0]
    buckets = [f.bucket for f in facts]
    merged = [f.acted_before_merge for f in facts if f.merged]
    return DaySums(
        newest_run_at=runs[-1].created_at,
        stage_names=[StageName(stage["id"], stage.get("label")) for stage in manifest],
        runs=len(runs),
        finished=len(finished),
        succeeded=sum(1 for r in finished if r.outcome in SUCCEEDED),
        needed_person=sum(1 for f in facts if f.needed_person),
        auto_merged=buckets.count(Bucket.AUTO_MERGED),
        human_review=buckets.count(Bucket.HUMAN_REVIEW),
        failed=buckets.count(Bucket.FAILED),
        other=buckets.count(Bucket.OTHER),
        merged_no_person=merged.count(False),
        merged_needed_person=merged.count(True),
        done_tasks=sorted({r.task_key for r in runs if _did_its_task(r, read)}),
        cost_usd=_cost(runs),
        cost_unknown_steps=sum(r.cost_unknown_steps for r in runs),
        costed_runs=sum(1 for r in runs if _costed(read.steps.get(r.id, []))),
        known_cost_usd=_cost(known),
        known_cost_runs=len(known),
        stages=stage_sums(steps, facts),
        models=model_usage(steps),
        edges=edge_runs([r.id for r in runs], steps, manifest) if runs[0].manifest_shape else [],
    )


def _value(run: Run) -> RunValue:
    total = None
    if run.started_at is not None and run.ended_at is not None:
        total = (run.ended_at - run.started_at).total_seconds()
    cost = float(run.cost_usd) if run.cost_unknown_steps == 0 else None
    return RunValue(total, run.machine_seconds, run.human_wait_seconds, cost)


def _values(runs: Sequence[Run], read: _Read) -> RunValues:
    finished = [r for r in runs if r.status == RunStatus.FINISHED]
    steps = [s for r in finished for s in read.steps.get(r.id, [])]
    return RunValues(runs=[_value(r) for r in finished], stages=stage_values(steps))


async def compute_days(session: AsyncSession, project_id: int, period: Period) -> list[ComputedDay]:
    """Compute each day of `period`, which is over, one without a run included."""
    scope = (Run.project_id == project_id, Run.created_at >= period.start, Run.created_at < period.end)
    read = await _read(session, scope)
    groups: dict[tuple[date, str, str], list[Run]] = defaultdict(list)  # each the oldest run first
    for run in read.runs:
        groups[run.created_at.date(), run.workflow_type, run.manifest_shape or ""].append(run)
    newest = select(Run.id, Run.manifest).where(Run.id.in_([runs[-1].id for runs in groups.values()]))
    manifests = dict((await session.execute(newest)).all()) if groups else {}
    versions: dict[date, list[ComputedVersion]] = defaultdict(list)
    for (day, workflow_type, shape), runs in groups.items():
        manifest = manifests[runs[-1].id] or []
        sums, values = _sums(runs, read, manifest), _values(runs, read)
        versions[day].append(ComputedVersion(workflow_type, shape, manifest, sums, values))
    still_open = {r.created_at.date() for r in read.runs if _is_open(r, read)}
    actions = await action_days(session, project_id, period)
    return [ComputedDay(a.day, a.day not in still_open, a, versions.get(a.day, [])) for a in actions]
