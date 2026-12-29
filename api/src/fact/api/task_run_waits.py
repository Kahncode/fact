"""
Where a task's latest run is while it goes, for the Tasks page's status: its stage and what it waits for.

Read in bulk from the runs' steps, never from Temporal (the run page's live `status` query is one run at a time):

- `gate`: its current step is another gate waiting for an answer (a plan to approve, a question to answer);
- `review`: its current step is `ChangeSet`'s `wait_for_review`;
- `deployment`: that step holds an approval until a person approves a deployment (its `details.awaiting_approval`);
- `ci`: its current step is `wait_for_ci`.

The current step is the latest not finished, else the latest, as the Runs page's `current_stage` reads it.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fact.api.run_schemas import CurrentStage
from fact.core.activity_contract import WAIT_FOR_CI, WAIT_FOR_REVIEW
from fact.core.enums import RunStatus, StepExecutor, StepStatus
from fact.core.gate_details import gate_details
from fact.core.models import Run, Step
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class RunWait(StrEnum):
    """What a run going on waits for."""

    gate = "gate"
    review = "review"
    ci = "ci"
    deployment = "deployment"


class RunWhere(BaseModel):
    stage: CurrentStage | None = None
    waiting_for: RunWait | None = None


_STAGE_WAITS = {WAIT_FOR_REVIEW: RunWait.review, WAIT_FOR_CI: RunWait.ci}


def _wait(step: Any) -> RunWait | None:  # noqa: ANN401 - a row of `_latest`
    if step.status == StepStatus.FINISHED:
        return None
    if wait := _STAGE_WAITS.get(step.stage_id):  # before the executor: the review wait is recorded as a gate step
        return wait
    if step.executor == StepExecutor.GATE and step.status == StepStatus.WAITING:
        return RunWait.gate
    return None


async def _latest(session: AsyncSession, run_ids: list[str]) -> dict[str, Any]:
    """Each run's latest step not finished, else its latest step."""
    columns = (Step.id, Step.run_id, Step.stage_id, Step.executor, Step.status)
    times = (Step.queued_at, Step.started_at)
    rows = (await session.execute(select(*columns, *times).where(Step.run_id.in_(run_ids)))).all()
    floor = datetime.min.replace(tzinfo=UTC)
    latest: dict[str, Any] = {}
    for row in rows:
        moment = row.started_at or row.queued_at or floor
        key = (row.status != StepStatus.FINISHED, moment)
        if row.run_id not in latest or key >= latest[row.run_id][0]:
            latest[row.run_id] = (key, row)
    return {run_id: row for run_id, (_, row) in latest.items()}


async def waiting_runs(session: AsyncSession, run_ids: Sequence[str]) -> set[str]:
    """Return those of the open runs `run_ids` that wait on a person, a review or CI."""
    if not run_ids:
        return set()
    return {run_id for run_id, step in (await _latest(session, list(run_ids))).items() if _wait(step) is not None}


async def _held(session: AsyncSession, steps: Sequence[Any]) -> set[str]:
    """Return the runs whose review wait holds an approval for a deployment, reading their waits' outputs alone."""
    ids = [s.id for s in steps if s.stage_id == WAIT_FOR_REVIEW and s.status != StepStatus.FINISHED]
    if not ids:
        return set()
    rows = await session.execute(select(Step.run_id, Step.outputs).where(Step.id.in_(ids)))
    return {run_id for run_id, outputs in rows if gate_details(outputs).awaiting_approval}


async def manifests(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    """Each run's stage manifest by run id, read for the runs that show a stage label alone."""
    rows = await session.execute(select(Run.id, Run.manifest).where(Run.id.in_(run_ids)))
    return {run_id: manifest or [] for run_id, manifest in rows.all()}


async def run_waits(session: AsyncSession, runs: Sequence[Run]) -> dict[str, RunWhere]:
    """Where each of `runs` still going is and what it waits for, by run id; a finished run is not listed."""
    active = [r for r in runs if r.status != RunStatus.FINISHED]
    if not active:
        return {}
    latest = await _latest(session, [r.id for r in active])
    stages = await manifests(session, [r.id for r in active])
    held = await _held(session, list(latest.values()))
    found: dict[str, RunWhere] = {}
    for run in active:
        step = latest.get(run.id)
        if step is None:
            found[run.id] = RunWhere()
            continue
        label = next((s.get("label") for s in stages.get(run.id, []) if s.get("id") == step.stage_id), None)
        stage = CurrentStage(id=step.stage_id, label=label or step.stage_id, status=step.status)
        waiting = RunWait.deployment if run.id in held else _wait(step)
        found[run.id] = RunWhere(stage=stage, waiting_for=waiting)
    return found
