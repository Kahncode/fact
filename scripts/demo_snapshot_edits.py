"""
The demo snapshot's edits (`docs/spec/20-site.md`, The demo: edited, and said so), read from `demo_edits.yaml`.

- `leave_out`: runs taken out whole, each with its reason: only for mishaps that say nothing about a real project.
- `stage`: runs made up to show a state the moment lacks, on a task of the snapshot, ending at the moment.
- Then each day on which nothing happened at all, between the first day anything did and the moment, is removed by
  moving every time before it forward one whole day (`remove_idle_days`): the order and every duration stay, as no
  run spans a removed day.
"""

import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from pathlib import Path

import yaml
from demo_snapshot_moment import delete_runs
from demo_snapshot_tables import KEPT, SnapshotError, columns
from fact.core.enums import RunOutcome, RunStatus, StepOutcome, StepStatus
from fact.core.model_columns import new_id
from fact.core.models import Run, Step
from fact.core.task_mirror_models import MirroredTask
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

EDITS = Path(__file__).with_name("demo_edits.yaml")
STORED = "%Y-%m-%d %H:%M:%S.%f"  # how SQLAlchemy writes a SQLite datetime


class StagedState(StrEnum):
    """Where a staged run is at the moment: open (`running`, `waiting` on a person, `queued`) or ended so."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    SUCCEEDED = "succeeded"
    NOTHING_TO_DO = "nothing_to_do"
    FAILED = "failed"
    NEEDS_HUMAN = "needs_human"
    STOPPED = "stopped"


class LeftOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str
    reason: str = Field(min_length=1)


class Staged(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str
    stages: list[str] = Field(min_length=1)
    state: StagedState
    minutes: int = Field(default=30, ge=1)  # how long before the moment it started
    workflow: str = "standard"


class Edits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    leave_out: list[LeftOut] = Field(default_factory=list)
    stage: list[Staged] = Field(default_factory=list)


def load_edits(path: Path) -> Edits:
    try:
        return Edits.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        msg = f"{path}: {exc}"
        raise SnapshotError(msg) from exc


def leave_out(session: Session, runs: Iterable[LeftOut]) -> int:
    ids = [r.run for r in runs]
    found = set(session.scalars(select(Run.id).where(Run.id.in_(ids))))
    if missing := [i for i in ids if i not in found]:
        msg = f"the edits leave out runs the snapshot does not hold: {', '.join(missing)}"
        raise SnapshotError(msg)
    delete_runs(session, ids)
    return len(ids)


_OUTCOMES = {
    StagedState.SUCCEEDED: (RunOutcome.SUCCEEDED, StepOutcome.PASSED),
    StagedState.NOTHING_TO_DO: (RunOutcome.NOTHING_TO_DO, StepOutcome.PASSED),
    StagedState.FAILED: (RunOutcome.FAILED, StepOutcome.FAILED_ERROR),
    StagedState.NEEDS_HUMAN: (RunOutcome.NEEDS_HUMAN, StepOutcome.NEEDS_HUMAN),
    StagedState.STOPPED: (RunOutcome.STOPPED, StepOutcome.STOPPED),
}


def stage(session: Session, project_id: int, staged: Staged, at: datetime) -> Run:
    """Add a made-up run of `staged.task` through its stages, started `minutes` before `at`, in its state then."""
    task = session.scalar(select(MirroredTask).where(MirroredTask.key == staged.task))
    if task is None:
        msg = f"the edits stage a run of {staged.task}, which the snapshot does not hold"
        raise SnapshotError(msg)
    start = at - timedelta(minutes=staged.minutes)
    manifest = session.scalar(
        select(Run.manifest).where(Run.workflow_type == staged.workflow).order_by(Run.created_at.desc()).limit(1)
    )
    run_id = new_id()
    outcome = _OUTCOMES.get(staged.state)
    run = Run(
        id=run_id, workflow_id=f"demo-staged-{run_id}", project_id=project_id, task_key=task.key, task_id=task.id,
        workflow_type=staged.workflow, trigger="scheduler", started_by="scheduler", manifest=manifest,
        created_at=start, started_at=None if staged.state == StagedState.QUEUED else start,
        ended_at=at if outcome else None, outcome=outcome[0] if outcome else None,
        status=RunStatus.FINISHED if outcome else RunStatus(staged.state.value),
    )  # fmt: skip
    session.add(run)
    if staged.state != StagedState.QUEUED:
        session.add_all(_staged_steps(run_id, staged, start, at, _executors(manifest)))
    return run


def _executors(manifest: object) -> dict[str, str]:
    stages = manifest.get("stages", []) if isinstance(manifest, dict) else manifest or []
    return {s["id"]: s.get("executor", "agent") for s in stages if isinstance(s, dict) and "id" in s}


def _staged_steps(run_id: str, staged: Staged, start: datetime, at: datetime, executors: dict[str, str]) -> list[Step]:
    share = (at - start) / len(staged.stages)
    last = len(staged.stages) - 1
    outcome = _OUTCOMES.get(staged.state)
    steps = []
    for n, stage_id in enumerate(staged.stages):
        begins = start + share * n
        step = Step(
            id=new_id(), run_id=run_id, stage_id=stage_id, executor=executors.get(stage_id, "agent"), attempt=1,
            queued_at=begins, started_at=begins, ended_at=begins + share,
            status=StepStatus.FINISHED, outcome=StepOutcome.PASSED,
        )  # fmt: skip
        if n == last and outcome is None:  # still going at the moment
            step.ended_at, step.outcome = None, None
            waiting = staged.state == StagedState.WAITING
            step.status = StepStatus.WAITING if waiting else StepStatus.RUNNING
            if waiting:
                step.executor = "gate"
        elif n == last and outcome is not None:
            step.outcome = outcome[1]
        steps.append(step)
    return steps


def _stored(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed


def _datetime_columns(db: sqlite3.Connection) -> list[tuple[str, str]]:
    found = []
    for table in KEPT:
        types = {row[1]: str(row[2]).upper() for row in db.execute(f'PRAGMA table_info("{table}")')}
        found += [(table, name) for name, _ in columns(db, table) if "DATE" in types[name] or "TIME" in types[name]]
    return found


def _moved(moment: datetime, idle: list[date]) -> datetime:
    """Return where `moment` goes once the `idle` days are gone; one on an idle day starts the next day kept."""
    while moment.date() in idle:
        moment = datetime.combine(moment.date() + timedelta(days=1), time.min)
    return moment + timedelta(days=sum(1 for d in idle if d > moment.date()))


def remove_idle_days(db: sqlite3.Connection, at: datetime) -> list[date]:
    """
    Remove each idle day before `at`'s by moving every earlier time forward; return the days removed.

    From the first run on, a day is idle when no run was going, whatever else happened on it (a task filed, say): that
    moves to the start of the next day kept. Before the first run, a day is idle when nothing happened at all.
    """
    at = at.astimezone(UTC).replace(tzinfo=None)
    busy: set[date] = {at.date()}
    for start, end in db.execute("SELECT created_at, ended_at FROM runs"):
        first, last = _stored(start).date(), _stored(end).date() if end else at.date()
        busy.update(first + timedelta(days=n) for n in range((last - first).days + 1))
    first_run = min(busy)
    cells = _datetime_columns(db)
    for table, column in cells:
        for (value,) in db.execute(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL'):  # noqa: S608
            if (day := _stored(value).date()) < first_run:
                busy.add(day)
    first = min(busy)
    idle = [d for d in (first + timedelta(days=n) for n in range((at.date() - first).days)) if d not in busy]
    if not idle:
        return []
    for table, column in cells:
        rows = db.execute(f'SELECT rowid, "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL').fetchall()  # noqa: S608
        for rowid, value in rows:
            if (moved := _moved(_stored(value), idle)) != _stored(value):
                db.execute(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?', (moved.strftime(STORED), rowid))  # noqa: S608
    return idle
