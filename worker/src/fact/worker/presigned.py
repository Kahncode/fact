"""
The runner's way to the artifact store (`docs/spec/secrets.md`, Credentials stay where they belong).

It asks the API for a presigned URL of one of its own runs' artifacts (`POST /artifact-urls`), then sends the bytes
straight to that URL: Supabase Storage hosted, the local store's `/presigned` route in local dev. It holds no storage
credential, and a presigned request carries none of the API client's own headers (its pool token never reaches
storage).
"""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Literal

import httpx

UPLOAD_CHUNK = 64 * 1024
URLS_PATH = "/artifact-urls"


def _read_at(path: Path, offset: int, size: int) -> bytes:
    with path.open("rb") as f:
        f.seek(offset)
        return f.read(size)


async def file_chunks(path: Path, size: int) -> AsyncIterator[bytes]:
    """
    Yield the first `size` bytes of `path`, as its `Content-Length` announced, even if the file grew since.

    The file is opened for each chunk and closed before it is yielded: a send canceled or failed mid-body (the live
    upload stopped at a step's end) leaves no handle open until the garbage collector finds the abandoned generator, and
    Windows refuses to delete or replace an open file (a retried attempt resets its step's files).
    """
    offset = 0
    while offset < size and (chunk := _read_at(path, offset, min(UPLOAD_CHUNK, size - offset))):
        offset += len(chunk)
        yield chunk


def presign_body(key: str, method: Literal["GET", "PUT"]) -> dict[str, str]:
    return {"key": key, "method": method}


def storage_request(
    http: httpx.AsyncClient, method: str, url: str, path: Path | None = None, size: int = 0
) -> httpx.Request:
    """
    Build a request to a presigned URL, sent with `http.send(..., auth=None)`: its transport and timeout only.

    None of the client's headers nor its auth go (a project run's run token, `fact.worker.run_scope.RunAuth`).

    An upload sends the first `size` bytes of `path` with a `Content-Length`, as S3 refuses a chunked body. With `size`
    0 it sends an empty body without opening `path`, which may not exist yet (a live transcript before its session).
    """
    timeout = {"timeout": http.timeout.as_dict()}
    if path is None:
        return httpx.Request(method, url, extensions=timeout)
    headers = {"Content-Length": str(size)}
    content = file_chunks(path, size) if size > 0 else b""
    return httpx.Request(method, url, headers=headers, content=content, extensions=timeout)


async def presign(http: httpx.AsyncClient, api_base: str, key: str, method: Literal["GET", "PUT"]) -> str:
    """Ask the API for a presigned URL; raises `httpx.HTTPError` when it refuses or cannot be reached."""
    response = await http.post(api_base + URLS_PATH, json=presign_body(key, method))
    response.raise_for_status()
    return str(response.json()["url"])
