"""
GitHub serving a private home over HTTP, for the loader's tests: 401 without its read token, as github.com answers.

A real git reads it (the dumb protocol: a bare repository's files), so what git does with the token is git's own.
"""

import base64
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from home_repo import HomeRepo, _git

TOKEN = "ghs_" + "home_read_7"


class PrivateHome(HomeRepo):
    """A home served at `url`; `private` False serves it to anyone."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.private, self.base_url = True, ""

    @property
    def url(self) -> str:
        return f"{self.base_url}{self.bare.name}"

    def push(self, files: dict[str, str]) -> str:
        sha = super().push(files)
        _git("update-server-info", cwd=self.bare)
        return sha

    def allows(self, authorization: str | None) -> bool:
        basic = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode("ascii")
        return not self.private or authorization == f"Basic {basic}"


class _Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args: object, home: PrivateHome, **kwargs: object) -> None:
        self.home = home
        super().__init__(*args, directory=str(home.bare.parent), **kwargs)  # type: ignore[arg-type]

    def do_GET(self) -> None:
        if self.home.allows(self.headers.get("Authorization")):
            super().do_GET()
            return
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        """Keep the test's output quiet."""


@contextmanager
def serving(home: PrivateHome) -> Iterator[PrivateHome]:
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(_Handler, home=home)) as server:
        home.base_url = f"http://127.0.0.1:{server.server_port}/"
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield home
        finally:
            server.shutdown()
            thread.join()
