"""
The current control worker's check-ins to Sentry's cron monitor `control-worker` (`fact.core.error_monitors`).

Every 5 minutes it asks Temporal whether it answers (`probe`) and checks in only once it did, so a missing check-in
tells either the control worker or `temporal` is down. An older generation, draining, never checks in.
"""

import asyncio
from collections.abc import Awaitable, Callable

from fact.core.error_monitors import CONTROL_WORKER_CHECK_IN_SECONDS, CONTROL_WORKER_CONFIG, CONTROL_WORKER_MONITOR
from fact.core.error_monitors import check_in as send_check_in
from fact.core.logging import get_logger
from sentry_sdk.crons.consts import MonitorStatus

log = get_logger(__name__)

type Probe = Callable[[], Awaitable[bool]]


async def check_in(probe: Probe) -> bool:
    """Check in `ok` once `probe` (a call to Temporal) succeeded; return whether it did."""
    try:
        answered = await probe()
    except Exception as exc:  # noqa: BLE001 - any failure to reach Temporal is a missed check-in, nothing more
        log.warning("temporal_not_answering", error=str(exc))
        return False
    if not answered:
        log.warning("temporal_not_answering", error="health check failed")
        return False
    send_check_in(CONTROL_WORKER_MONITOR, MonitorStatus.OK, CONTROL_WORKER_CONFIG)
    return True


async def check_in_while_current(
    probe: Probe, current: Callable[[], bool], interval_s: float = CONTROL_WORKER_CHECK_IN_SECONDS
) -> None:
    """Check in every `interval_s` while this worker is the current one, until canceled."""
    while True:
        if current():
            await check_in(probe)
        await asyncio.sleep(interval_s)
