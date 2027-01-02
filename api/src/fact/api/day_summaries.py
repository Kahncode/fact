"""
Stores and reads the day summaries Insights answers from (`docs/spec/ui-insights.md`, Computed once, up to yesterday).

`ensure_days` computes the days of a period that need it, then stores them: those never computed, of other definitions
(`DEFINITIONS`), or not settled and last computed before today (UTC). A `ProjectDay` row says its day was computed, for
every workflow at once. Nothing else computes a day.

Two requests may compute one day at once: each replaces the day whole, in a transaction that first writes, so locks,
its `ProjectDay` row, so the second one waits for the first and then stores the same.
"""

from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta

from fact.api.day_compute import ComputedDay, ComputedVersion, compute_days
from fact.api.day_figures import DEFINITIONS, DaySums, RunValues, Summary, ValuedSummary
from fact.api.insight_periods import Period, day_start
from fact.api.insight_schemas import DayActions, StageMove
from fact.api.stage_moves import version_moves
from fact.core.day_summary_models import DaySummary, ProjectDay
from sqlalchemy import ColumnElement, delete, insert, or_, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

BATCH_DAYS = 7  # computed at once: a first load of 90 days never holds more of them in memory

type Moves = dict[tuple[str, str], list[list[str]]]  # by workflow type and shape


def _batches(days: Sequence[date]) -> Iterator[Period]:
    """Group `days`, in order, into periods of at most `BATCH_DAYS` days in a row."""
    batch: list[date] = []
    for day in days:
        if batch and (len(batch) == BATCH_DAYS or day - batch[-1] > timedelta(days=1)):
            yield Period(batch[0], batch[-1])
            batch = []
        batch.append(day)
    if batch:
        yield Period(batch[0], batch[-1])


def _in(model: type[DaySummary | ProjectDay], project_id: int, period: Period) -> tuple[ColumnElement[bool], ...]:
    return model.project_id == project_id, model.day >= period.first, model.day <= period.last


async def ensure_days(session: AsyncSession, project_id: int, period: Period, now: datetime) -> None:
    """Compute and store the days of `period` that need it; commits."""
    today = day_start(now.astimezone(UTC).date())
    usable = select(ProjectDay.day).where(
        *_in(ProjectDay, project_id, period),
        ProjectDay.definitions == DEFINITIONS,
        or_(ProjectDay.settled, ProjectDay.computed_at >= today),
    )
    stored = set(await session.scalars(usable))
    moves: Moves = {}
    for batch in _batches([day for day in period.days() if day not in stored]):
        days = await compute_days(session, project_id, batch)
        await _add_moves(session, project_id, days, moves)
        await _store(session, project_id, days, moves, now)
        await session.commit()


async def _add_moves(session: AsyncSession, project_id: int, days: Sequence[ComputedDay], moves: Moves) -> None:
    """Read the moves of the versions in `days` not in `moves` yet."""
    for version in (v for day in days for v in day.versions):
        key = version.workflow_type, version.shape
        if key not in moves:
            manifest = version.manifest if version.shape else None
            found = await version_moves(session, project_id, version.workflow_type, manifest)
            moves[key] = [[move.source, move.target] for move in found]


def _version_row(version: ComputedVersion, moves: Moves) -> dict[str, object]:
    return {
        "workflow_type": version.workflow_type,
        "manifest_shape": version.shape,
        "sums": version.sums.model_dump(mode="json"),
        "run_values": version.values.model_dump(mode="json"),
        "moves": moves[version.workflow_type, version.shape],
    }


async def _store(
    session: AsyncSession, project_id: int, days: Sequence[ComputedDay], moves: Moves, now: datetime
) -> None:
    """Replace what is stored of `days`."""
    common = {
        d.day: {
            "project_id": project_id,
            "day": d.day,
            "settled": d.settled,
            "computed_at": now,
            "definitions": DEFINITIONS,
        }
        for d in days
    }
    rows = [
        common[d.day]
        | {
            "actions_opened": d.actions.opened,
            "actions_resolved": d.actions.resolved,
            "actions_outstanding": d.actions.outstanding,
        }
        for d in days
    ]
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    upsert = dialect.insert(ProjectDay).values(rows)  # by day, so two requests never wait for each other in a circle
    again = {name: upsert.excluded[name] for name in rows[0] if name not in {"project_id", "day"}}
    await session.execute(
        upsert.on_conflict_do_update(index_elements=[ProjectDay.project_id, ProjectDay.day], set_=again)
    )
    replaced = DaySummary.project_id == project_id, DaySummary.day.in_(list(common))
    await session.execute(delete(DaySummary).where(*replaced).execution_options(synchronize_session=False))
    if versions := [common[d.day] | _version_row(v, moves) for d in days for v in d.versions]:
        await session.execute(insert(DaySummary), versions)


async def read_sums(session: AsyncSession, project_id: int, period: Period) -> list[Summary]:
    """Read the project's summaries of `period`, without their per-run values."""
    query = select(DaySummary.day, DaySummary.manifest_shape, DaySummary.sums)
    found = await session.execute(query.where(*_in(DaySummary, project_id, period)))
    return [Summary(day, shape, DaySums.model_validate(sums)) for day, shape, sums in found.all()]


async def read_values(
    session: AsyncSession, project_id: int, workflow_type: str, period: Period
) -> list[ValuedSummary]:
    """Read one workflow's summaries of `period`, with their per-run values."""
    query = select(DaySummary.day, DaySummary.manifest_shape, DaySummary.sums, DaySummary.run_values)
    query = query.where(*_in(DaySummary, project_id, period), DaySummary.workflow_type == workflow_type)
    return [
        ValuedSummary(day, shape, DaySums.model_validate(sums), RunValues.model_validate(values))
        for day, shape, sums, values in (await session.execute(query)).all()
    ]


async def read_actions(session: AsyncSession, project_id: int, period: Period) -> list[DayActions]:
    """Read the human actions of each day of `period`, which is computed."""
    query = select(
        ProjectDay.day, ProjectDay.actions_opened, ProjectDay.actions_resolved, ProjectDay.actions_outstanding
    )
    found = await session.execute(query.where(*_in(ProjectDay, project_id, period)).order_by(ProjectDay.day))
    return [
        DayActions(day=day, opened=opened, resolved=resolved, outstanding=outstanding)
        for day, opened, resolved, outstanding in found.all()
    ]


async def read_moves(session: AsyncSession, project_id: int, workflow_type: str, shape: str) -> list[StageMove]:
    """Read the moves of a version from the summary of it computed last, which has every one made until then."""
    query = (
        select(DaySummary.moves)
        .where(
            DaySummary.project_id == project_id,
            DaySummary.workflow_type == workflow_type,
            DaySummary.manifest_shape == shape,
        )
        .order_by(DaySummary.computed_at.desc(), DaySummary.day.desc())
        .limit(1)
    )
    return [StageMove(source=source, target=target) for source, target in await session.scalar(query) or []]
