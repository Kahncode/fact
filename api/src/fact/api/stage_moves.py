"""
The moves runs make between stages (`docs/spec/ui-runs.md`, Where the shape comes from; `ui-insights.md`, Stages).

A run's move goes from one step's stage to the next one's, in the order the steps started. A folded stage (the
framework's checkpoint) is passed over, and no move leaves the stages any agent step can lead to for another stage: the
graph draws none. A run that asked therefore also moved from the stage that asked to the one it went on to.
"""

import itertools
from collections import Counter
from collections.abc import Collection, Sequence
from datetime import UTC, datetime

from fact.api.insight_schemas import EdgeRuns, StageMove
from fact.api.insight_stages import utc
from fact.core.enums import StagePlace
from fact.core.models import Run, Step
from fact.core.stage_manifest_models import Manifest, shape_hash
from sqlalchemy import Select, Subquery, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession


def _placed(manifest: Manifest, place: StagePlace) -> list[str]:
    return [stage["id"] for stage in manifest if stage.get("place") == place]


def _sequence(project_id: int, workflow_type: str, manifest: Manifest, passed_over: Collection[str]) -> Subquery:
    """Select each step's stage (`target`) with the one its run ran before it (`source`), `passed_over` aside."""
    order = (func.coalesce(Step.started_at, Step.queued_at), Step.attempt, Step.id)
    return (
        select(
            func.lag(Step.stage_id).over(partition_by=Step.run_id, order_by=order).label("source"),
            Step.stage_id.label("target"),
        )
        .join(Run, Run.id == Step.run_id)
        .where(
            Run.project_id == project_id,
            Run.workflow_type == workflow_type,
            Run.manifest_shape == shape_hash(manifest),
            Step.stage_id.not_in(passed_over),
        )
        .subquery()
    )


def _pairs(sequence: Subquery, boxed: Collection[str]) -> Select[tuple[str, str]]:
    source, target = sequence.c.source, sequence.c.target
    return select(source, target).where(
        source.is_not(None), source != target, or_(source.not_in(boxed), target.in_(boxed))
    )


async def version_moves(
    session: AsyncSession, project_id: int, workflow_type: str, manifest: Manifest | None
) -> list[StageMove]:
    """Return every move a run of `manifest`'s version ever made: one query, which returns the stage pairs alone."""
    if not manifest:
        return []
    folded, boxed = _placed(manifest, StagePlace.FOLDED), _placed(manifest, StagePlace.ANY_AGENT_STEP)
    sequences = [_sequence(project_id, workflow_type, manifest, out) for out in (folded, folded + boxed)]
    query = union(*(_pairs(sequence, boxed) for sequence in sequences))
    found = sorted((await session.execute(query)).all())
    return [StageMove(source=source, target=target) for source, target in found]


def _began(step: Step) -> tuple[datetime, int]:
    return utc(step.started_at) if step.started_at else datetime.max.replace(tzinfo=UTC), step.attempt


def edge_runs(runs: Collection[str], steps: Sequence[Step], manifest: Manifest) -> list[EdgeRuns]:
    """
    Count `runs`' way out of each stage, from their `steps`: the first move each made from it.

    One per run and stage, so the edges out of a stage add up to the runs that moved on from it.
    """
    folded, boxed = set(_placed(manifest, StagePlace.FOLDED)), set(_placed(manifest, StagePlace.ANY_AGENT_STEP))
    ran: dict[str, list[str]] = {run_id: [] for run_id in runs}
    for step in sorted(steps, key=_began):
        if step.run_id in ran and step.stage_id not in folded:
            ran[step.run_id].append(step.stage_id)
    counts: Counter[tuple[str, str]] = Counter()
    for stages in ran.values():
        first: dict[str, str] = {}
        for source, target in itertools.pairwise(stages):
            if source != target and (source not in boxed or target in boxed):
                first.setdefault(source, target)
        counts.update(first.items())
    return [EdgeRuns(source=source, target=target, runs=n) for (source, target), n in sorted(counts.items())]
