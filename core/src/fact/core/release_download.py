"""
The one downloader of a pinned release file (`docs/guides/dependencies.md`, How an install step downloads).

`fetch(url, sha256)` returns the file's bytes once their SHA-256 matches the pin. A network error, a timeout, a 429 or
a 5xx is tried again, `ATTEMPTS` times in all, with growing delays; any other 4xx and a checksum that differs fail at
once. The final error names the URL, the attempts and the last failure.

Every pinned tool goes through it: betterleaks (`fact.core.betterleaks`), the Temporal CLI and the time-skipping test
server (`testing/temporal_cli.py`, `testing/temporal_test_server.py`), all installed by `scripts/install_tools.py` (CI's
`.github/actions/tools`, `scripts/setup.py`). `scripts/release_downloads.py` (CI's `lint`) refuses a release download
anywhere else. Standard library only, and importing nothing of fact: the images run `betterleaks.py` alone at build,
with this file beside it, before the workspace is installed.
"""

import hashlib
import http.client
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from http import HTTPStatus

ATTEMPTS = 5
FIRST_DELAY_S = 2.0  # then 4, 8, 16: about 30 s of waiting before the last attempt
TIMEOUT_S = 120
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class ReleaseDownloadError(RuntimeError):
    """The file could not be had: a refused URL, a failure that is not retried, the last attempt failed, a checksum."""


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme in {"https", "file"} or (parts.scheme == "http" and parts.hostname in LOOPBACK):
        return
    msg = f"refusing to download from {url}: only https (or a file, or a server on this machine)"
    raise ReleaseDownloadError(msg)


def _retried(exc: Exception) -> bool:
    """Whether a failure may pass on its own: a 429 or 5xx, a network error or a timeout; never another HTTP status."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == HTTPStatus.TOO_MANY_REQUESTS or exc.code >= HTTPStatus.INTERNAL_SERVER_ERROR
    return isinstance(exc, (OSError, http.client.HTTPException))


def _get(url: str, timeout_s: float) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout_s) as response:  # noqa: S310 - the scheme is checked
        return response.read()


def fetch(
    url: str,
    sha256: str,
    *,
    attempts: int | None = None,
    first_delay_s: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> bytes:
    """Download `url`, retrying what may pass, and return its bytes once their SHA-256 is `sha256`."""
    _check_url(url)
    attempts = ATTEMPTS if attempts is None else max(attempts, 1)
    first_delay_s = FIRST_DELAY_S if first_delay_s is None else first_delay_s
    data = b""
    for attempt in range(1, attempts + 1):
        try:
            data = _get(url, TIMEOUT_S)
            break
        except (OSError, http.client.HTTPException) as exc:
            if not _retried(exc):
                msg = f"downloading {url} failed on attempt {attempt}, not retried: {exc}"
                raise ReleaseDownloadError(msg) from exc
            if attempt == attempts:
                msg = f"downloading {url} failed after {attempts} attempts, the last with: {exc}"
                raise ReleaseDownloadError(msg) from exc
            sleep(first_delay_s * 2 ** (attempt - 1))
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        msg = f"{url} has SHA-256 {digest}, not the pinned {sha256}"
        raise ReleaseDownloadError(msg)
    return data
