"""
`fact dev`'s sign-in link: once the API is up, a one-time URL that signs the browser in to the UI, printed and opened.

The API exchanges its code once, within minutes, for the session cookie (`fact.api.routers.auth`). The link opens on
the UI's Vite dev server, which forwards `/auth` to the API, so the cookie is the UI's own. A pinned `fact dev`, whose API
serves the built UI on another host, also prints a link on the API's origin: a cookie is set per host, and each code
works once. Each `fact dev` asks for its links once; a failed request is said and tried again a little later.
"""

import time
import webbrowser
from collections.abc import Callable, Sequence

import httpx
from fact.cli import api_client
from fact.cli.supervisor import Changes, port_open
from fact.cli.web_dev import ui_url
from fact.core.api_paths import API_PREFIX
from fact.core.settings import Settings

CODES_PATH = f"{API_PREFIX}/auth/local/codes"
RETRY_S = 10.0


class SignInLink:
    """
    Restarter: once `ready()` (the API accepts connections), print a sign-in link per origin, once; open the first.

    `origins` defaults to the UI's Vite dev server alone.
    """

    def __init__(  # noqa: PLR0913 (the test seams)
        self,
        settings: Settings,
        log: Callable[[str], None],
        *,
        ready: Callable[[], bool] | None = None,
        open_url: Callable[[str], object] = webbrowser.open,
        clock: Callable[[], float] = time.monotonic,
        origins: Sequence[str] | None = None,
    ) -> None:
        self._origins = list(origins) if origins is not None else [ui_url()]
        self._log, self._open, self._clock = log, open_url, clock
        self._ready = ready or (lambda: port_open(settings.api.host, settings.api.port))
        self._next = 0.0
        self.done = False

    def __call__(self) -> Changes | None:
        if self.done or self._clock() < self._next or not self._ready():
            return None
        self._next = self._clock() + RETRY_S
        try:
            with api_client.make_client(None) as client:
                paths = [self._code_path(client) for _ in self._origins]  # one code per origin: each works once
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            self._log(f"cannot get a sign-in link from the API ({exc}); trying again in {RETRY_S:.0f} s")
            return None
        self.done = True
        urls = [f"{origin}{path}" for origin, path in zip(self._origins, paths, strict=True)]
        for origin, url in zip(self._origins, urls, strict=True):
            self._log(f"Sign in to the UI on {origin} (one-time link, valid for minutes): {url}")
        self._open(urls[0])
        return None

    @staticmethod
    def _code_path(client: httpx.Client) -> str:
        response = client.post(CODES_PATH)
        response.raise_for_status()
        return str(response.json()["path"])
