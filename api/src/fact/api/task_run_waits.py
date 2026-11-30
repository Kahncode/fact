"""
Where a task's latest run is while it goes, for the Tasks page's status: its stage and what it waits for.

Read in bulk from the runs' steps, never from Temporal (the run page's live `status` query is one run at a time):

- `gate`: its current step is a gate waiting for an answer (a plan to approve, a question to answer);
- `review`: its current step is `ChangeSet`'s `wait_for_review`;
- `ci`: its current step is `wait_for_ci`;
- `usage_limit`: the run is `waiting` after an agent step the Claude usage limit refused, until that step's
  `resume_at`.

The current step is the latest not finished, else the latest, as the Runs page's `current_stage` reads it.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fact.api.run_schemas import CurrentStage
from fact.core.activity_contract import WAIT_FOR_CI, WAIT_FOR_REVIEW
from fact.core.enums import RunStatus, StepKind, StepOutcome, StepStatus
from fact.core.models import Run, Step
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class RunWait(StrEnum):
    """What a run going on waits for."""

    gate = "gate"
    review = "review"
    ci = "ci"
    usage_limit = "usage_limit"


class RunWhere(BaseModel):
    stage: CurrentStage | None = None
    waiting_for: RunWait | None = None
    resume_at: datetime | None = None


_STAGE_WAITS = {WAIT_FOR_REVIEW: RunWait.review, WAIT_FOR_CI: RunWait.ci}


def _resume_at(outputs: Any) -> datetime | None:  # noqa: ANN401 - a step's JSON outputs
    value = outputs.get("resume_at") if isinstance(outputs, dict) else None
    try:
        moment = datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None
    return moment.replace(tzinfo=UTC) if moment and moment.tzinfo is None else moment


def _wait(run: Run, step: Any) -> tuple[RunWait | None, datetime | None]:  # noqa: ANN401 - a row of `_latest`
    if step.status != StepStatus.FINISHED:
        if step.kind == StepKind.GATE and step.status == StepStatus.WAITING:
            return RunWait.gate, None
        return _STAGE_WAITS.get(step.stage_id), None
    if run.status == RunStatus.WAITING and step.outcome == StepOutcome.RATE_LIMITED:
        return RunWait.usage_limit, _resume_at(step.outputs)
    return None, None


async def _latest(session: AsyncSession, run_ids: list[str]) -> dict[str, Any]:
    """Each run's latest step not finished, else its latest step."""
    columns = (Step.run_id, Step.stage_id, Step.kind, Step.status, Step.outcome, Step.outputs)
    times = (Step.queued_at, Step.started_at)
    rows = (await session.execute(select(*columns, *times).where(Step.run_id.in_(run_ids)))).all()
    floor = datetime.min.replace(tzinfo=UTC)
    latest: dict[str, Any] = {}
    for row in rows:
        moment = row.started_at or row.queued_at or floor
        key = (row.status != StepStatus.FINISHED, moment if moment.tzinfo else moment.replace(tzinfo=UTC))
        if row.run_id not in latest or key >= latest[row.run_id][0]:
            latest[row.run_id] = (key, row)
    return {run_id: row for run_id, (_, row) in latest.items()}


async def run_waits(session: AsyncSession, runs: Sequence[Run]) -> dict[str, RunWhere]:
    """Where each of `runs` still going is and what it waits for, by run id; a finished run is not listed."""
    active = [r for r in runs if r.status != RunStatus.FINISHED]
    if not active:
        return {}
    latest = await _latest(session, [r.id for r in active])
    found: dict[str, RunWhere] = {}
    for run in active:
        step = latest.get(run.id)
        if step is None:
            found[run.id] = RunWhere()
            continue
        label = next((s.get("label") for s in run.manifest or [] if s.get("id") == step.stage_id), None)
        stage = CurrentStage(id=step.stage_id, label=label or step.stage_id, status=step.status)
        waiting_for, resume_at = _wait(run, step)
        found[run.id] = RunWhere(stage=stage, waiting_for=waiting_for, resume_at=resume_at)
    return found
