"""
Live step output: while a step runs, its log and transcript reach the artifact store, every minute while followed.

`LiveOutput.run` uploads each local file whole, through a presigned URL (`fact.worker.presigned`), each time it grew:
its scrubbed copy (`fact.worker.scrubbed_output`), caught up first, never the raw file the agent writes. Like that:
S3 has no append, and a whole file replaces what an earlier try of a retried activity left, so readers never see
another try's bytes as a prefix of this one's. Its first upload goes at once, even of an empty file, which empties
the artifact. A larger file is sent less often (at most `LIVE_RATE` bytes a second on average), so a long transcript
costs no more bandwidth than a short one. It is best effort: a failed scan or send is tried again on the next tick,
and the upload at step end stays the final reconcile (`flush(final=True)`, the job log's). Live uploads are plain; that
final one is compressed, as every final upload of a text is (`fact.core.text_artifacts`).

After each upload it tells the API (`POST /artifact-writes`), which wakes the output streams reading the file at once
(on S3 the API never sees the upload itself) and answers whether anyone follows the step. While nobody does, each file
goes only every `IDLE_TICKS` ticks, as every upload is a storage request; so it does when the API did not say.

`push` sends one file now, between ticks. An interactive turn pushes its transcript events each time it reads some
(`fact.worker.harness_session`), so a person reads the reply as it is written; from its first push on, the step's other
outputs go at every tick too, whoever follows.
"""

import asyncio
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from fact.core.logging import get_logger
from fact.core.secrets import SecretsError
from fact.core.text_artifacts import compress_file
from fact.worker import presigned
from fact.worker.scrubbed_output import ScrubbedCopy

log = get_logger(__name__)

LIVE_INTERVAL = 60.0  # seconds between looks
IDLE_TICKS = 5  # looks between two uploads of a file while nobody follows the step
LIVE_RATE = 512 * 1024  # bytes a second a file's uploads average at most
WRITES_PATH = "/artifact-writes"  # where a live upload is told to the API
URL_REUSE = 60.0  # seconds a presigned URL is used before asking for a new one (they live longer)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


class LiveOutput:
    """Uploads each file's scrubbed copy (artifact key to copy) whole, each time it grew, every `interval` s or less often."""

    def __init__(  # noqa: PLR0913
        self,
        http: httpx.AsyncClient,
        api_base: str,
        files: dict[str, ScrubbedCopy],
        interval: float,
        *,
        rate: float = LIVE_RATE,
        clock: Callable[[], float] = time.monotonic,
        followable: bool = True,
    ) -> None:
        """`followable`: the files are a step's outputs, which streams follow; else the API is told nothing."""
        self._http, self._api, self._files, self._interval = http, api_base.rstrip("/"), files, interval
        self._rate, self._clock = rate, clock
        self._sent = dict.fromkeys(files, -1)  # bytes the artifact holds; -1 until the first upload emptied it
        self._due = dict.fromkeys(files, 0.0)  # when the next upload of each file may go, by its size
        self._idle_due = dict.fromkeys(files, 0.0)  # and when it may while nobody follows the step
        self._followable = followable
        self._followed = False  # the API's last answer: a stream follows the step
        self._pushed = False  # an interactive turn: a person is reading it
        self._urls: dict[str, tuple[str, float]] = {}  # key -> (presigned PUT, when it was issued)
        self._sending = asyncio.Lock()  # held by each live upload, so `retire` waits for the one in flight
        self._retired: set[str] = set()  # keys whose final upload went elsewhere: never sent again

    async def run(self) -> None:
        """Send until canceled; the first send goes at once."""
        while True:
            await self.flush()
            await asyncio.sleep(self._interval)

    async def flush(self, *, final: bool = False) -> None:
        """Upload each file that grew since its last upload, once its turn has come; `final` sends all of each now."""
        for key in self._files:
            await self._send(key, final=final)

    async def push(self, key: str) -> bool:
        """
        Upload `key`'s file now if it grew and its size lets it, then wake the API's streams reading it.

        Return whether it was uploaded. Best effort, as every live upload: what it did not send goes on the next tick.
        """
        self._pushed = True
        return await self._send(key, final=False)

    async def tell(self, key: str) -> None:
        """Tell the API `key` was uploaded, which wakes its streams, and note whether the step is followed."""
        self._followed = False  # unless it says so: a lost answer costs the slow pace, never needless uploads
        try:
            response = await self._http.post(self._api + WRITES_PATH, json={"key": key})
            response.raise_for_status()
            self._followed = bool(response.json()["followed"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.debug("live_output_wake_failed", key=key, error=str(exc) or type(exc).__name__)

    def _is_due(self, key: str) -> bool:
        live = self._followed or self._pushed or not self._followable
        return self._clock() >= (self._due[key] if live else max(self._due[key], self._idle_due[key]))

    async def _send(self, key: str, *, final: bool) -> bool:
        if not await self._upload(key, final=final):
            return False
        if self._followable:
            await self.tell(key)
        return True

    async def _upload(self, key: str, *, final: bool) -> bool:
        copy = self._files[key]
        try:
            await asyncio.to_thread(copy.catch_up, final=final)
        except SecretsError as exc:
            log.warning("live_output_unscanned", key=key, error=str(exc))
        async with self._sending:  # sized under the lock: a push and a tick never send a shorter file last
            path, size = copy.path, _size(copy.path)
            if key in self._retired or not (final or (size != self._sent[key] and self._is_due(key))):
                return False
            if not await (self._put_compressed(key, path) if final else self._put(key, path, size)):
                return False
            self._sent[key] = size
            now = self._clock()
            self._due[key], self._idle_due[key] = now + size / self._rate, now + IDLE_TICKS * self._interval
            return True

    async def retire(self, key: str) -> None:
        """
        Stop sending `key`, once its live upload in flight (if any) has landed: its final upload follows.

        Without it, a live upload sent before the final one could land after it and replace it with fewer bytes.
        """
        async with self._sending:
            self._retired.add(key)

    async def _put_compressed(self, key: str, path: Path) -> bool:
        with tempfile.TemporaryDirectory(prefix="fact-upload-", ignore_cleanup_errors=True) as folder:
            packed = Path(folder) / "compressed"
            try:
                await asyncio.to_thread(compress_file, path, packed)
            except OSError as exc:
                log.warning("live_output_failed", key=key, error=str(exc) or type(exc).__name__)
                return False
            return await self._put(key, packed, _size(packed))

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
