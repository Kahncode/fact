"""
Live step output: while a step runs, its new log and transcript bytes reach the artifact store about once a second.

`LiveOutput.run` tails local files and appends what is new to their artifacts (`PATCH /artifacts/<key>?offset=N`,
idempotent at an offset already written). It is best effort: a failed send is tried again on the next tick, and the
upload at step end stays the final reconcile, so a lost chunk never changes the file the step leaves.
"""

import asyncio
from pathlib import Path

import httpx
from fact.core.logging import get_logger

log = get_logger(__name__)

LIVE_INTERVAL = 1.0  # seconds between sends
LIVE_CHUNK = 1024 * 1024  # bytes per request, under the API's limit
CONFLICT = 409


def _read(path: Path, offset: int) -> bytes:
    try:
        with path.open("rb") as f:
            f.seek(offset)
            return f.read(LIVE_CHUNK)
    except FileNotFoundError:
        return b""


class LiveOutput:
    """Appends the new bytes of each local file (artifact key to path) to its artifact, every `interval` seconds."""

    def __init__(self, http: httpx.AsyncClient, artifacts_url: str, files: dict[str, Path], interval: float) -> None:
        self._http, self._url, self._files, self._interval = http, artifacts_url.rstrip("/"), files, interval
        self._sent = dict.fromkeys(files, 0)  # bytes of each file the artifact holds

    async def run(self) -> None:
        """Send until cancelled."""
        while True:
            await asyncio.sleep(self._interval)
            await self.flush()

    async def flush(self) -> None:
        """Send what each file gained since the last send."""
        for key, path in self._files.items():
            await self._send_new(key, path)

    async def _send_new(self, key: str, path: Path) -> None:
        while chunk := _read(path, offset := self._sent[key]):
            try:
                response = await self._http.patch(f"{self._url}/{key}", params={"offset": offset}, content=chunk)
            except (httpx.HTTPError, OSError) as exc:
                log.debug("live_output_failed", key=key, error=str(exc) or type(exc).__name__)
                return
            if response.status_code == CONFLICT:  # the artifact holds less than we sent: resend from its end
                self._sent[key] = min(int(response.json()["size"]), offset)
                if self._sent[key] == offset:
                    return
                continue
            if response.is_error:
                log.debug("live_output_failed", key=key, status=response.status_code)
                return
            self._sent[key] = offset + len(chunk)
