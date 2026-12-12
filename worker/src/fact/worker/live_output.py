"""
Live step output: while a step runs, its log and transcript reach the artifact store about once a second.

`LiveOutput.run` uploads each local file whole, through a presigned URL (`fact.worker.presigned`), each time it grew:
its scrubbed copy (`fact.worker.scrubbed_output`), caught up first, never the raw file the agent writes. Like that:
S3 has no append, and a whole file replaces what an earlier try of a retried activity left, so readers never see
another try's bytes as a prefix of this one's. Its first upload goes at once, even of an empty file, which empties
the artifact. A larger file is sent less often (at most `LIVE_RATE` bytes a second on average), so a long transcript
costs no more bandwidth than a short one. It is best effort: a failed scan or send is tried again on the next tick,
and the upload at step end stays the final reconcile (`flush(final=True)`, the job log's).

`push` sends one file now, between ticks, and tells the API it did (`POST /artifact-writes`), which wakes the output
streams reading it at once: on S3 the API never sees the upload itself. An interactive turn pushes its transcript
events each time it reads some (`fact.worker.harness_session`), so a person reads the reply as it is written.
"""

import asyncio
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from fact.core.logging import get_logger
from fact.core.secrets import SecretsError
from fact.worker import presigned
from fact.worker.scrubbed_output import ScrubbedCopy

log = get_logger(__name__)

LIVE_INTERVAL = 1.0  # seconds between looks
LIVE_RATE = 512 * 1024  # bytes a second a file's uploads average at most
WRITES_PATH = "/artifact-writes"  # where a push tells the API it uploaded
URL_REUSE = 60.0  # seconds a presigned URL is used before asking for a new one (they live longer)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


class LiveOutput:
    """Uploads each file's scrubbed copy (artifact key to copy) whole, each time it grew, every `interval` s at most."""

    def __init__(  # noqa: PLR0913
        self,
        http: httpx.AsyncClient,
        api_base: str,
        files: dict[str, ScrubbedCopy],
        interval: float,
        *,
        rate: float = LIVE_RATE,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http, self._api, self._files, self._interval = http, api_base.rstrip("/"), files, interval
        self._rate, self._clock = rate, clock
        self._sent = dict.fromkeys(files, -1)  # bytes the artifact holds; -1 until the first upload emptied it
        self._due = dict.fromkeys(files, 0.0)  # when the next upload of each file may go
        self._urls: dict[str, tuple[str, float]] = {}  # key -> (presigned PUT, when it was issued)
        self._sending = asyncio.Lock()  # held by each live upload, so `retire` waits for the one in flight
        self._retired: set[str] = set()  # keys whose final upload went elsewhere: never sent again

    async def run(self) -> None:
        """Send until canceled; the first send goes at once."""
        while True:
            await self.flush()
            await asyncio.sleep(self._interval)

    async def flush(self, *, final: bool = False) -> None:
        """Upload each file that grew since its last upload, once its turn has come; `final` sends every line now."""
        for key in self._files:
            await self._send(key, final=final)

    async def push(self, key: str) -> bool:
        """
        Upload `key`'s file now if it grew and its turn has come, then wake the API's streams reading it.

        Return whether it was uploaded. Best effort, as every live upload: what it did not send goes on the next tick.
        """
        if not await self._send(key, final=False):
            return False
        try:
            response = await self._http.post(self._api + WRITES_PATH, json={"key": key})
        except httpx.HTTPError as exc:
            log.debug("live_output_wake_failed", key=key, error=str(exc) or type(exc).__name__)
        else:
            if response.is_error:
                log.debug("live_output_wake_failed", key=key, status=response.status_code)
        return True

    async def _send(self, key: str, *, final: bool) -> bool:
        copy = self._files[key]
        try:
            await asyncio.to_thread(copy.catch_up, final=final)
        except SecretsError as exc:
            log.warning("live_output_unscanned", key=key, error=str(exc))
        async with self._sending:  # sized under the lock: a push and a tick never send a shorter file last
            path, size = copy.path, _size(copy.path)
            due = final or self._clock() >= self._due[key]
            if size == self._sent[key] or not due or key in self._retired:
                return False
            if not await self._put(key, path, size):
                return False
            self._sent[key] = size
            self._due[key] = self._clock() + size / self._rate
            return True

    async def retire(self, key: str) -> None:
        """
        Stop sending `key`, once its live upload in flight (if any) has landed: its final upload follows.

        Without it, a live upload sent before the final one could land after it and replace it with fewer bytes.
        """
        async with self._sending:
            self._retired.add(key)

    async def _put(self, key: str, path: Path, size: int) -> bool:
        try:
            url = await self._url(key)
            response = await self._http.send(presigned.storage_request(self._http, "PUT", url, path, size), auth=None)
        except (httpx.HTTPError, OSError, KeyError, ValueError) as exc:
            log.debug("live_output_failed", key=key, error=str(exc) or type(exc).__name__)
            self._urls.pop(key, None)
            return False
        if response.is_error:
            log.debug("live_output_failed", key=key, status=response.status_code)
            self._urls.pop(key, None)  # expired or refused: ask for a new one next time
            return False
        return True

    async def _url(self, key: str) -> str:
        cached = self._urls.get(key)
        if cached is not None and self._clock() - cached[1] < URL_REUSE:
            return cached[0]
        url = await presigned.presign(self._http, self._api, key, "PUT")
        self._urls[key] = (url, self._clock())
        return url
