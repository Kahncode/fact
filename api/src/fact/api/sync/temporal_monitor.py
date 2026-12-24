"""
The task sync service's check-ins to Sentry's cron monitor `temporal` (`fact.core.error_monitors`): Temporal answers.

Every 5 minutes the service, which always runs, asks Temporal for its health and checks in only once it answered, so a
missing check-in says Temporal is down. A failure is logged and never stops the service.
"""

from fact.api.temporal import TemporalConnection
from fact.core.error_monitors import TEMPORAL_CONFIG, TEMPORAL_MONITOR, check_in
from fact.core.logging import get_logger
from sentry_sdk.crons.consts import MonitorStatus

log = get_logger(__name__)


async def check_temporal(temporal: TemporalConnection) -> bool:
    """Check in `ok` once Temporal answered a health check; return whether it did."""
    try:
        client = await temporal.client()
        answered = await client.service_client.check_health()
    except Exception as exc:  # noqa: BLE001 - any failure to reach Temporal is a missed check-in, nothing more
        log.warning("temporal_not_answering", error=str(exc))
        return False
    if not answered:
        log.warning("temporal_not_answering", error="health check failed")
        return False
    check_in(TEMPORAL_MONITOR, MonitorStatus.OK, TEMPORAL_CONFIG)
    return True
