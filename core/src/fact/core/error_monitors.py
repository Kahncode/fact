"""
Sentry's cron monitors of the hosted factory (`docs/spec/telemetry.md`, Monitors): the services are up.

Each check-in declares its monitor's config (upserted by Sentry), so nobody creates a monitor by hand:

- `temporal`: Temporal answers. The task sync service, which always runs, checks in every 5 minutes, only after a call to
  Temporal succeeded (`fact.api.sync.temporal_monitor`); down after no check-in for 15 minutes.

Without Sentry (no DSN) nothing is sent and every helper here is a no-op.
"""

from fact.core.error_reports import reporting
from sentry_sdk.crons import capture_checkin
from sentry_sdk.types import MonitorConfig

TEMPORAL_MONITOR = "temporal"
TEMPORAL_CHECK_IN_SECONDS = 300.0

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
