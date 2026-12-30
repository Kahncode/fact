"""
The hosted factory deletes a run's files 30 days after it ended (`docs/spec/observability.md`, Retention).

`delete_old_files`, called once a day until none is left (`fact.api.sync.daily`) and only when the artifacts are on S3 (a local factory is cleaned by hand,
`fact cleanup`): the runs that ended more than `FILE_RETENTION` ago and are not marked yet, the oldest first, at most
`RUNS_PER_BATCH`. Each run's files go, then its row is marked (`runs.files_deleted_at`), so one cut in between
deletes again and loses nothing. A run whose delete fails is logged and left unmarked for the next batch. The rows stay,
with their handoff notes.
"""

import asyncio
from datetime import datetime, timedelta

from fact.api.events import ChangeType, changed
from fact.api.sync.budget import Deadline
from fact.core.artifacts import ArtifactStore, LocalArtifactStore, run_prefix
from fact.core.enums import RunStatus
from fact.core.logging import get_logger
from fact.core.models import Run
from sqlalchemy import Row, select, update
from starlette.datastructures import State

log = get_logger(__name__)

FILE_RETENTION = timedelta(days=30)
RUNS_PER_BATCH = 200


async def delete_old_files(state: State, deadline: Deadline, now: datetime) -> list[str]:
    """Delete the files of the runs due; return the runs marked."""
    store: ArtifactStore = state.artifacts
    if isinstance(store, LocalArtifactStore):
        return []
    due = (
        select(Run.id, Run.project_id)
        .where(Run.files_deleted_at.is_(None), Run.ended_at < now - FILE_RETENTION, Run.status == RunStatus.FINISHED)
        .order_by(Run.ended_at, Run.id)
        .limit(RUNS_PER_BATCH)
    )
    async with state.sessions() as session:
        runs = (await session.execute(due)).all()
    marked: list[str] = []
    for run in runs:
        if deadline.passed():
            break
        if await _delete(state, run, now):
            marked.append(run.id)
    return marked


async def _delete(state: State, run: Row[tuple[str, int]], now: datetime) -> bool:
    """Delete the run's files, then mark its row; False when the store failed."""
    try:
        await asyncio.to_thread(state.artifacts.delete_prefix, run_prefix(run.id))
    except Exception as exc:  # noqa: BLE001 (whatever the store raised: the run is tried again in the next batch)
        log.warning("run_files_delete_failed", run_id=run.id, error=str(exc))
        return False
    async with state.sessions() as session:
        await session.execute(update(Run).where(Run.id == run.id).values(files_deleted_at=now))
        changed(session, ChangeType.RUN, [run.id], run.project_id)
        await session.commit()
    return True
