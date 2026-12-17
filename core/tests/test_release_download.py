"""The shared downloader retries what may pass (a 5xx, a 429, a dropped connection) and nothing else."""

import hashlib
import http.server
import io
import tarfile
import threading
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.core import betterleaks, release_download

BODY = b"the release"
DROP = 0  # a scripted answer: close the connection without a response


class _Release(http.server.BaseHTTPRequestHandler):
    """Answers each GET with the next scripted status (200 serves `body`), then 200 once the script is spent."""

    script: list[int]
    body: bytes
    requests: list[str]

    def do_GET(self) -> None:
        self.requests.append(self.path)
        status = self.script.pop(0) if self.script else 200
        if status == DROP:
            self.close_connection = True
            return
        body = self.body if status == HTTPStatus.OK else b"no"
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:  # quiet
        return


@pytest.fixture
def server() -> Iterator[type[_Release]]:
    handler = type("Release", (_Release,), {"script": [], "body": BODY, "requests": []})
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    handler.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        yield handler
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _archive() -> bytes:
    content = b"#!/bin/sh\necho betterleaks\n"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tarred:
        member = tarfile.TarInfo("betterleaks")
        member.size = len(content)
        tarred.addfile(member, io.BytesIO(content))
    return buffer.getvalue()


def test_a_502_then_the_file_installs_the_tool(
    server: type[_Release], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server.body = _archive()
    failures = [HTTPStatus.BAD_GATEWAY.value]
    server.script = list(failures)
    monkeypatch.setattr(betterleaks, "RELEASE_URL", server.url)  # type: ignore[attr-defined]
    monkeypatch.setitem(betterleaks.SHA256, "linux_x64", hashlib.sha256(server.body).hexdigest())
    monkeypatch.setattr(release_download, "FIRST_DELAY_S", 0)

    path = betterleaks.install(tmp_path / "tools répo", "linux_x64")

    assert path.read_bytes().startswith(b"#!/bin/sh")
    assert len(server.requests) == len(failures) + 1


@pytest.mark.parametrize(
    ("script", "requests", "delays", "error"),
    [
        ([429, DROP, 503], 4, [2, 4, 8], None),
        ([404], 1, [], "on attempt 1, not retried"),
        ([500, 502, 503, 504, 500], 5, [2, 4, 8, 16], "after 5 attempts"),
    ],
    ids=["passing-failures-are-retried", "a-404-fails-at-once", "the-last-attempt-gives-up"],
)
def test_retries(
    server: type[_Release], script: list[int], requests: int, delays: list[float], error: str | None
) -> None:
    server.script = script
    url = f"{server.url}/tool.tar.gz"  # type: ignore[attr-defined]
    slept: list[float] = []
    if error is None:
        assert release_download.fetch(url, hashlib.sha256(BODY).hexdigest(), sleep=slept.append) == BODY
    else:
        with pytest.raises(release_download.ReleaseDownloadError, match=error) as raised:
            release_download.fetch(url, hashlib.sha256(BODY).hexdigest(), sleep=slept.append)
        assert url in str(raised.value)
    assert len(server.requests) == requests
    assert slept == delays


def test_a_file_whose_sha256_differs_is_refused(server: type[_Release]) -> None:
    with pytest.raises(release_download.ReleaseDownloadError, match="SHA-256"):
        release_download.fetch(f"{server.url}/tool.tar.gz", "0" * 64, sleep=pytest.fail)  # type: ignore[attr-defined]


def test_plain_http_to_another_machine_is_refused() -> None:
    with pytest.raises(release_download.ReleaseDownloadError, match="refusing"):
        release_download.fetch("http://example.com/tool.tar.gz", "0" * 64)


def test_an_executable_another_checkout_installed_and_runs_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every checkout shares one tools folder, and Windows refuses to replace an executable that runs."""

    def refused(_self: Path, _target: Path) -> None:
        raise PermissionError

    monkeypatch.setattr(Path, "replace", refused)
    path = tmp_path / "tool.exe"
    with pytest.raises(PermissionError):  # nobody installed it: a real failure
        release_download.write_executable(path, b"mine")
    path.write_bytes(b"theirs")
    release_download.write_executable(path, b"mine")
    assert path.read_bytes() == b"theirs"
    assert list(tmp_path.iterdir()) == [path]
