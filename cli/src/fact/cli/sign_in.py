"""
`fact dev`'s sign-in link: once the API is up, a one-time URL that signs the browser in to the UI, printed and opened.

The API exchanges its code once, within minutes, for the session cookie (`fact.api.routers.auth`). The link opens on
the UI's Vite dev server, which forwards `/auth` to the API, so the cookie is the UI's own. Each `fact dev` asks for
one link; a failed request is said and tried again a little later.
"""

import time
import webbrowser
from collections.abc import Callable

import httpx
from fact.cli import api_client
from fact.cli.supervisor import Changes, port_open
from fact.cli.web_dev import ui_url
from fact.core.settings import Settings

CODES_PATH = "/api/v1/auth/local/codes"
RETRY_S = 10.0


class SignInLink:
    """Restarter: once `ready()` (the API accepts connections), print and open the UI's sign-in link, once."""

    def __init__(
        self,
        settings: Settings,
        log: Callable[[str], None],
        *,
        ready: Callable[[], bool] | None = None,
        open_url: Callable[[str], object] = webbrowser.open,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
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
                response = client.post(CODES_PATH)
                response.raise_for_status()
                path = response.json()["path"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            self._log(f"cannot get a sign-in link from the API ({exc}); trying again in {RETRY_S:.0f} s")
            return None
        self.done = True
        url = f"{ui_url()}{path}"
        self._log(f"Sign in to the UI (one-time link, valid for minutes): {url}")
        self._open(url)
        return None
