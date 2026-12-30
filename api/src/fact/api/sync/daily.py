"""
The foreman's work that is about no project, once a day on its own.

The old webhook deliveries are pruned, then the files attached to a chat's message a day ago are deleted, never sent or
sent since (`fact.api.sync.chat_uploads`), then the hosted factory deletes the files of the runs that ended long ago, whatever
their project, a quiet one's too (`fact.api.sync.run_files`): batch after batch, until none is left or the foreman stops.

When it last ran is a row of `sync_leases`, taken in one `UPDATE ... WHERE` a day went by, so of two instances of the
service one does it, and a restart does not do it again.
"""

import math
from collections.abc import Callable
from datetime import datetime, timedelta

from fact.api.sync.budget import Deadline
from fact.api.sync.chat_uploads import delete_old_uploads
from fact.api.sync.run_files import delete_old_files
from fact.api.webhook_deliveries import prune_deliveries
from fact.core.db import changed_rows
from fact.core.logging import get_logger
from fact.core.task_mirror_models import SyncLease
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import State

log = get_logger(__name__)

DAILY = "daily"
EVERY = timedelta(days=1)


async def run_daily(state: State, now: datetime, stopped: Callable[[], bool] = lambda: False) -> timedelta:
    """Do the day's work if a day went by since it last ran; return how long until it is due again."""
    async with state.sessions() as session:
        row = await session.get(SyncLease, DAILY)
        if row is None:
            session.add(SyncLease(name=DAILY))
            try:
                await session.commit()
            except IntegrityError:  # the other instance's
                await session.rollback()
        elif row.started_at is not None and now - row.started_at < EVERY:
            return row.started_at + EVERY - now
        due = or_(SyncLease.started_at.is_(None), SyncLease.started_at <= now - EVERY)
        taken = await changed_rows(
            session,
            update(SyncLease)
            .where(SyncLease.name == DAILY, due)
            .values(started_at=now)
            .execution_options(synchronize_session=False),
        )
        if taken:  # one transaction: a failure leaves the day's work due
            log.info("task_sync_daily_done", pruned_deliveries=await prune_deliveries(session, now))
        await session.commit()
    if taken:
        await _old_files(state, now, stopped)
    return EVERY


async def _old_files(state: State, now: datetime, stopped: Callable[[], bool]) -> None:
    deadline, deleted = Deadline(math.inf, stopped=stopped), 0
    uploads = await delete_old_uploads(state, deadline, now)
    while runs := await delete_old_files(state, deadline, now):
        deleted += len(runs)
    log.info("task_sync_old_files_deleted", runs=deleted, uploads=uploads)
