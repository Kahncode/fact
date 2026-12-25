"""
Sentry's cron monitors of the hosted factory (`docs/spec/telemetry.md`, Monitors): the services are up.

Each check-in declares its monitor's config (upserted by Sentry), so nobody creates a monitor by hand:

- `sync`: each full pass of the task sync service checks in at its start and its end (`in_progress`, then `ok` or
  `error`: `pass_started`, `pass_ended`); down when a pass errors, outruns an hour or none started in time. A pass cut
  by a restart is closed `ok` when the next process starts it again (`fact.api.sync.service`). First syncs never
  check in;
- `temporal`: Temporal answers. The task sync service, which always runs, checks in every 5 minutes, only after a call to
  Temporal succeeded (`fact.api.sync.temporal_monitor`); down after no check-in for 15 minutes.

Without Sentry (no DSN) nothing is sent and every helper here is a no-op.
"""

from fact.core.error_reports import reporting
from sentry_sdk.crons import capture_checkin
from sentry_sdk.crons.consts import MonitorStatus
from sentry_sdk.types import MonitorConfig

SYNC_MONITOR = "sync"
TEMPORAL_MONITOR = "temporal"
TEMPORAL_CHECK_IN_SECONDS = 300.0

# The hosted task sync service starts a full pass an hour after the last one started (`task_sync.interval_seconds`),
# whatever the minute, each stopping within 55 minutes (`task_sync.max_seconds`): an interval, not a crontab. Late by
# 10 minutes is down, as is a pass over an hour
SYNC_CONFIG: MonitorConfig = {
    "schedule": {"type": "interval", "value": 60, "unit": "minute"},
    "timezone": "UTC",
    "checkin_margin": 10,
    "max_runtime": 60,
}
# The next check-in is due 5 minutes after the last one, and 10 minutes late is down: 15 minutes without one
TEMPORAL_CONFIG: MonitorConfig = {
    "schedule": {"type": "interval", "value": 5, "unit": "minute"},
    "checkin_margin": 10,
}


def check_in(
    monitor: str, status: str, config: MonitorConfig, check_in_id: str | None = None, duration: float | None = None
) -> str | None:
    """Send a check-in of `monitor` with its config; return its id, None without Sentry."""
    if not reporting():
        return None
    return capture_checkin(
        monitor_slug=monitor, check_in_id=check_in_id, status=status, duration=duration, monitor_config=config
    )


def pass_started() -> str | None:
    """Check in a full pass of the task sync `in_progress`; return its check-in's id, None without Sentry."""
    return check_in(SYNC_MONITOR, MonitorStatus.IN_PROGRESS, SYNC_CONFIG)


def pass_ended(check_in_id: str | None, *, ok: bool) -> None:
    """Check in the end of the full pass `check_in_id` started: `ok`, or `error` when it raised."""
    check_in(SYNC_MONITOR, MonitorStatus.OK if ok else MonitorStatus.ERROR, SYNC_CONFIG, check_in_id)
