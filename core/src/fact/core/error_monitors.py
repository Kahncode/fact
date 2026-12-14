"""
Sentry's cron monitors of the hosted factory (`docs/spec/10-observability.md`, Monitors): the services are up.

Each check-in declares its monitor's config (upserted by Sentry), so nobody creates a monitor by hand:

- `sync`: each task sync pass checks in at its start and its end (`in_progress`, then `ok` or `error`,
  `monitored_pass`); down when a pass errors or none started in time;
- `control-worker`: the current control worker checks in every 5 minutes, only after a call to Temporal succeeded
  (`fact.worker.error_monitor`), so it also tells that `temporal` answers.

Without Sentry (no DSN) nothing is sent and every helper here is a no-op.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fact.core.error_reports import reporting
from sentry_sdk.crons import capture_checkin
from sentry_sdk.crons.consts import MonitorStatus

SYNC_MONITOR = "sync"
CONTROL_WORKER_MONITOR = "control-worker"
CONTROL_WORKER_CHECK_IN_SECONDS = 300.0

# The hosted task sync is a Railway cron starting a pass every hour (`.railway/railway.py`, `cronSchedule`), each pass
# stopping within 55 minutes (`task_sync.max_seconds`): late by 10 minutes is down, as is a pass over an hour
SYNC_CONFIG: dict[str, Any] = {
    "schedule": {"type": "crontab", "value": "0 * * * *"},
    "timezone": "UTC",
    "checkin_margin": 10,
    "max_runtime": 60,
}
CONTROL_WORKER_CONFIG: dict[str, Any] = {
    "schedule": {"type": "interval", "value": 5, "unit": "minute"},
    "checkin_margin": 15,
}


def check_in(
    monitor: str, status: str, config: dict[str, Any], check_in_id: str | None = None, duration: float | None = None
) -> str | None:
    """Send a check-in of `monitor` with its config; return its id, None without Sentry."""
    if not reporting():
        return None
    return capture_checkin(
        monitor_slug=monitor, check_in_id=check_in_id, status=status, duration=duration, monitor_config=config
    )


@asynccontextmanager
async def monitored_pass(monitor: str = SYNC_MONITOR, config: dict[str, Any] = SYNC_CONFIG) -> AsyncIterator[None]:
    """Check in `in_progress` at the start, then `ok` at the end, or `error` when the block raises (re-raised)."""
    started = check_in(monitor, MonitorStatus.IN_PROGRESS, config)
    try:
        yield
    except BaseException:
        check_in(monitor, MonitorStatus.ERROR, config, started)
        raise
    check_in(monitor, MonitorStatus.OK, config, started)
