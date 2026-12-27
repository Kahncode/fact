"""
Keep what a sync holds in the database alive while it works: a project's hold (`hold.py`), the to-read list's lease.

A holder renews its row every `RENEW`; one that stops renewing is dead after `TTL`, and another may take the row over.
How a row is taken, renewed and freed is its owner's.
"""

import asyncio
import contextlib
import os
import socket
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fact.core.logging import get_logger

log = get_logger(__name__)

TTL = timedelta(seconds=90)  # a holder that did not renew for this long is dead
RENEW = timedelta(seconds=20)

type Clock = Callable[[], datetime]


def now_utc() -> datetime:
    return datetime.now(UTC)


def holder_id() -> str:
    """Name one holder: this process's host and pid, and a random part."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


class LostHoldError(Exception):
    """The hold expired and another holder took it, or its row is gone: the work under it stops."""


@asynccontextmanager
async def renewed(renew: Callable[[], Awaitable[bool]], clock: Clock, name: str, holder: str) -> AsyncGenerator[None]:
    """
    Call `renew` every `RENEW` while the block runs; one that returns False (not ours any more) cancels the block.

    A renewal that raises is tried again at the next tick: the hold counts as lost only once renewals failed until its
    `TTL` ran out, when another holder may take it. The block then raises `LostHoldError`. The caller releases the hold
    itself.
    """
    task = asyncio.current_task()
    lost = asyncio.Event()

    async def keep() -> None:
        expires = clock() + TTL
        while True:
            await asyncio.sleep(RENEW.total_seconds())
            try:
                ours = await renew()
            except Exception:  # a dropped connection, a locked SQLite: try again at the next tick
                log.warning("task_sync_hold_renewal_failed", held=name, holder=holder, exc_info=True)
                ours = clock() < expires
            else:
                expires = clock() + TTL
            if not ours:
                log.error("task_sync_hold_lost", held=name, holder=holder)
                lost.set()
                if task is not None:
                    task.cancel()
                return

    renewer = asyncio.create_task(keep())
    try:
        yield
    except asyncio.CancelledError:
        if lost.is_set():
            raise LostHoldError(name) from None
        raise
    finally:
        renewer.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await renewer
