"""
`Wake`: what a loop sleeps on between its rounds, so another task can have it run its next round now.

A runner's heartbeat and config rounds sleep on one each (`capacity.Advertiser`, `config_versions.ConfigVersions`):
its settings read again with a pool joined wake them (`runner_config.read_again`), so the pool is advertised and its
project loaded at once rather than at their next interval. Losing a wake (a restart) only waits for that interval.
"""

import asyncio
from contextlib import suppress


class Wake:
    """An event a loop's sleep returns early on; a wake while the loop runs its round ends its next sleep at once."""

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def set(self) -> None:
        """Have the loop run its next round now."""
        self._event.set()

    async def sleep(self, seconds: float) -> None:
        """Return after `seconds`, or as soon as `set` is called (at once if it was since the last sleep)."""
        with suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._event.wait()
        self._event.clear()
