"""
What a cloud upgrade reads and records (`docs/spec/upgrades.md`, Upgrades, items 4 and 5; `fact.cli.cloud_upgrade`).

`upgrade_runs` lists every open run pinned to a version other than the API's, with when its version stopped being
current (the drain limit counts from it) and whether it is in a long wait (it holds no slot and asks for none: a gate,
a question, a review wait, `fact.sdk.slots`), and every run the upgrade stopped whose task has not
started again yet. The upgrade's progress is a row per run it stopped (`UpgradeRestart`), so a control worker
restarted part way finds it here. Every time is the API's (`now` with them), so the worker compares no clock of its own.

A breaking upgrade's runs (cause `breaking`, `fact.api.breaking_upgrade`) are its own and never listed here, and while
one holds the factory nothing is: a task the cloud upgrade started again would be refused.
"""

from datetime import UTC, datetime
from typing import Literal

from fact.api.upgrade_hold import open_upgrade
from fact.core.enums import RunStatus
from fact.core.generations import SHORT_SHA
from fact.core.model_columns import utcnow
from fact.core.models import Project, Run
from fact.core.version_models import FactoryVersion, UpgradeRestart
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

OPEN = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)
BREAKING = "breaking"  # the cause of a breaking upgrade's rows (`fact.api.breaking_upgrade.CAUSE`)
Cause = Literal["long_wait", "drain_limit"]  # the cloud upgrade's
RecordedCause = Literal["long_wait", "drain_limit", "breaking"]  # with a breaking upgrade's


class RestartOut(BaseModel):
    cause: RecordedCause
    stop_at: datetime  # when the upgrade asked the run to stop: the stop limit counts from it
    forced_at: datetime | None  # when it was terminated, past the stop limit
    done_at: datetime | None  # when its task started again (or would not)
    note: str | None  # why its task did not start again


class UpgradeRunOut(BaseModel):
    run_id: str
    project: str
    task_key: str
    status: str
    outcome: str | None
    factory_sha: str  # the 12 characters of its build id
    superseded_at: datetime | None  # when its version stopped being current; None while it is the API's
    long_wait: bool  # open, holding no slot and asking for none
    restart: RestartOut | None  # the upgrade's record of it, once it asked it to stop


class UpgradeRunsOut(BaseModel):
    now: datetime  # the API's clock, for the drain and stop limits
    factory_sha: str  # the API's version
    runs: list[UpgradeRunOut]


class RestartIn(BaseModel):
    cause: Cause


class RestartUpdate(BaseModel):
    forced: bool = False  # it was terminated now
    done: bool = False  # its task started again now, or will not (`note` says why)
    note: str | None = None


def _aware(value: datetime | None) -> datetime | None:
    """SQLite gives back naive times: every time stored here is UTC."""
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


def restart_out(row: UpgradeRestart) -> RestartOut:
    return RestartOut(
        cause=row.cause,  # type: ignore[arg-type] - written from `RecordedCause` only
        stop_at=_aware(row.stop_at) or utcnow(),
        forced_at=_aware(row.forced_at),
        done_at=_aware(row.done_at),
        note=row.note,
    )


async def _superseded(session: AsyncSession, current: str) -> dict[str, datetime | None]:
    """Each recorded version's short SHA to when it stopped being current, and `""` to the earliest `current_at`."""
    versions = (await session.scalars(select(FactoryVersion))).all()
    found: dict[str, datetime | None] = {v.factory_sha[:SHORT_SHA]: _aware(v.superseded_at) for v in versions}
    found[current[:SHORT_SHA]] = None
    # a version the API never recorded is older than every one it did: it stopped being current by the first one
    found[""] = min((_aware(v.current_at) for v in versions), default=None)
    return found


async def upgrade_runs(session: AsyncSession, factory_sha: str) -> UpgradeRunsOut:
    """Return the open runs on other versions than `factory_sha`, and the runs the upgrade has not restarted yet."""
    current = factory_sha[:SHORT_SHA]
    if await open_upgrade(session) is not None:
        return UpgradeRunsOut(now=utcnow(), factory_sha=factory_sha, runs=[])
    rows = (
        await session.execute(
            select(Run, Project.name, UpgradeRestart)
            .join(Project, Project.id == Run.project_id)
            .outerjoin(UpgradeRestart, UpgradeRestart.run_id == Run.id)
            .where(
                or_(
                    Run.status.in_(OPEN) & Run.worker_version.is_not(None),
                    UpgradeRestart.run_id.is_not(None) & UpgradeRestart.done_at.is_(None),
                ),
                or_(UpgradeRestart.run_id.is_(None), UpgradeRestart.cause != BREAKING),
            )
            .order_by(Run.created_at, Run.id)
        )
    ).all()
    superseded = await _superseded(session, factory_sha)
    found = []
    for run, project, restart in rows:
        short = (run.worker_version or "").partition("+")[0]
        if short == current and restart is None:
            continue
        found.append(
            UpgradeRunOut(
                run_id=run.id,
                project=project,
                task_key=run.task_key,
                status=run.status,
                outcome=run.outcome,
                factory_sha=short,
                superseded_at=superseded.get(short, superseded[""]),
                long_wait=run.status in OPEN and not run.holds_slot and run.wants_slot_at is None,
                restart=None if restart is None else restart_out(restart),
            )
        )
    return UpgradeRunsOut(now=utcnow(), factory_sha=factory_sha, runs=found)
