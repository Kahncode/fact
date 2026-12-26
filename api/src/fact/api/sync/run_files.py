"""
The hosted factory deletes a run's files 30 days after it ended (`docs/spec/observability.md`, Retention).

`delete_old_files`, called once a day until none is left (`fact.api.sync.daily`) and only when the artifacts are on S3 (a local factory is cleaned by hand,
`fact cleanup`): the runs that ended more than `FILE_RETENTION` ago and are not marked yet, the oldest first, at most
`RUNS_PER_BATCH`. Each run's files go, then its row is marked (`runs.files_deleted_at`), so one cut in between
deletes again and loses nothing. A run whose delete fails is logged and left unmarked for the next batch. The rows stay.

The handoff note stays while the task's next run would read it (`_next_run_reads`), the run marked `handoff_kept`. Each
batch asks the database which of those alone, at most `RUNS_PER_BATCH`, no longer need it: their task closed, or a later
run of it ended.
"""

import asyncio
from collections.abc import Sequence
from datetime import datetime, timedelta

from fact.api.events import ChangeType, changed
from fact.api.sync.budget import Deadline
from fact.core.artifacts import ArtifactStore, LocalArtifactStore, handoff_key, run_prefix
from fact.core.enums import RunStatus, RunTrigger
from fact.core.logging import get_logger
from fact.core.models import Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, Row, and_, exists, not_, or_, select, tuple_, update
from sqlalchemy.orm import aliased
from starlette.datastructures import State

log = get_logger(__name__)

FILE_RETENTION = timedelta(days=30)
RUNS_PER_BATCH = 200


def _next_run_reads() -> ColumnElement[bool]:
    """
    Whether the next run of the run's task would read the note it left, as a start chooses it.

    The task is open, and the run is its latest that ended (`run_start.latest_handoff`), its draft not settled, or, for
    a planning run to read, its latest that ended and was no planning run (`task_branches.task_work`).
    """
    later, planning = aliased(Run), Run.trigger == RunTrigger.PLAN
    task_open = exists().where(MirroredTask.id == Run.task_id, MirroredTask.state.is_distinct_from("closed"))
    superseded = exists().where(
        later.project_id == Run.project_id,
        later.task_key == Run.task_key,
        later.status == RunStatus.FINISHED,
        later.started_at.is_not(None),
        tuple_(later.created_at, later.id) > tuple_(Run.created_at, Run.id),
        or_(planning, later.trigger != RunTrigger.PLAN),
    )
    settled = exists().where(
        RunOutputRow.run_id == Run.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    return and_(Run.started_at.is_not(None), task_open, not_(superseded), not_(and_(planning, settled)))


async def delete_old_files(state: State, deadline: Deadline, now: datetime) -> list[str]:
    """Delete the files of the runs due, then the kept notes no run would read now; return the runs marked."""
    store: ArtifactStore = state.artifacts
    if isinstance(store, LocalArtifactStore):
        return []
    reads = _next_run_reads()
    due = (
        select(Run.id, Run.project_id, reads.label("keep_note"))
        .where(Run.files_deleted_at.is_(None), Run.ended_at < now - FILE_RETENTION, Run.status == RunStatus.FINISHED)
        .order_by(Run.ended_at, Run.id)
        .limit(RUNS_PER_BATCH)
    )
    unread = select(Run.id, Run.project_id).where(Run.handoff_kept.is_(True), not_(reads)).limit(RUNS_PER_BATCH)
    async with state.sessions() as session:
        runs, notes = (await session.execute(due)).all(), (await session.execute(unread)).all()
    marked: list[str] = []
    for run in runs:
        if deadline.passed():
            return marked
        if await _delete(state, run, keep_note=run.keep_note, files_deleted_at=now):
            marked.append(run.id)
    await _delete_notes(state, deadline, notes)
    return marked


async def _delete_notes(state: State, deadline: Deadline, runs: Sequence[Row[tuple[str, int]]]) -> None:
    for run in runs:
        if deadline.passed():
            return
        await _delete(state, run, keep_note=False)


async def _delete(state: State, run: Row, *, keep_note: bool, **marks: datetime) -> bool:
    """Delete the run's files, all but its note with `keep_note`, then mark its row; False when the store failed."""
    keep = [handoff_key(run.id)] if keep_note else []
    try:
        await asyncio.to_thread(state.artifacts.delete_prefix, run_prefix(run.id), keep)
    except Exception as exc:  # noqa: BLE001 (whatever the store raised: the run is tried again in the next batch)
        log.warning("run_files_delete_failed", run_id=run.id, error=str(exc))
        return False
    async with state.sessions() as session:
        await session.execute(update(Run).where(Run.id == run.id).values(handoff_kept=keep_note, **marks))
        changed(session, ChangeType.RUN, [run.id], run.project_id)
        await session.commit()
    return True
