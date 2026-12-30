"""
Artifacts (`docs/spec/secrets.md`, Credentials stay where they belong).

A runner asks for presigned URLs of its own runs' artifacts (`POST /artifact-urls`) and uploads and downloads through
them, straight to the store: Supabase Storage hosted, the API's own `/presigned` routes on the local folder
(`fact.api.routers.presigned`). After each live upload it says so (`POST /artifact-writes`), which wakes the output
streams reading that file at once, whatever the store, and is told whether anyone follows the step. The UI reads
through `GET /artifacts/{key}`, as does an anonymous visitor for a public project's runs. `PUT /artifacts/{key}` goes
through the API and stores a text scrubbed (`fact.core.artifacts`), while a runner's presigned upload holds what it
scrubbed itself. No worker of this version calls that `PUT`; one of an earlier version does, for its runs' handoff
notes, which are now on their rows.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal
from urllib.parse import quote

from fact.api.auth import RUNNER, USER
from fact.api.auth.policy import project, runner
from fact.api.auth.resolvers import by_artifact
from fact.api.auth.scope import require_artifact_pool
from fact.api.deps import get_artifacts, get_session
from fact.api.events import Broker
from fact.core.artifacts import (
    ArtifactStore,
    InvalidArtifactKeyError,
    LocalArtifactStore,
    validate_key,
)
from fact.core.text_artifacts import GZIP_MAGIC, decompressed, is_text
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Store = Annotated[ArtifactStore, Depends(get_artifacts)]
Session = Annotated[AsyncSession, Depends(get_session)]
TEXT_SUFFIXES = (".log", ".jsonl")
LIVE_NAMES = ("output.log", "transcript.jsonl", "events.jsonl")  # the files a running step appends to
READ_CHUNK = 64 * 1024


class ArtifactUrlRequest(BaseModel):
    """The artifact a runner reads (`GET`) or writes (`PUT`): a key under `runs/<run id>/` of its own pool's runs."""

    key: str
    method: Literal["GET", "PUT"]


class ArtifactUrl(BaseModel):
    """A presigned URL: send `method` to `url` with no credential of your own, until `expires_at`."""

    url: str
    method: Literal["GET", "PUT"]
    expires_at: datetime


class ArtifactWrite(BaseModel):
    """A running step's live output a runner just uploaded through a presigned URL."""

    key: str


class ArtifactWritten(BaseModel):
    """Whether an output stream follows the step now: its runner uploads live output less often while none does."""

    followed: bool


def _key(key: str) -> str:
    try:
        return validate_key(key)
    except InvalidArtifactKeyError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _live_key(key: str) -> str:
    """Return `key` when it names a running step's live output; 400 otherwise."""
    _key(key)
    if PurePosixPath(key).name not in LIVE_NAMES or not key.startswith("runs/"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Only a step's {', '.join(LIVE_NAMES)} are live outputs")
    return key


def download_headers(key: str) -> tuple[str, Literal["inline", "attachment"], dict[str, str]]:
    """Media type, disposition and headers of an artifact: only logs are text, anything else is a download."""
    text = key.endswith(TEXT_SUFFIXES)  # artifact content is untrusted agent output
    media = "text/plain; charset=utf-8" if text else "application/octet-stream"
    return media, "inline" if text else "attachment", {"X-Content-Type-Options": "nosniff"}


def file_response(store: ArtifactStore, key: str, *, as_stored: bool = False) -> Response:
    """
    Return the artifact's content as a download; 404 when it does not exist.

    A compressed text is decompressed as it is sent, unless `as_stored` asks for its stored bytes.
    """
    media, disposition, headers = download_headers(key)
    return stored_file(store, key, media, headers, disposition=disposition, as_stored=as_stored)


def stored_file(  # noqa: PLR0913 - the response's parts
    store: ArtifactStore,
    key: str,
    media: str,
    headers: dict[str, str],
    *,
    disposition: Literal["inline", "attachment"] = "inline",
    as_stored: bool = False,
    name: str | None = None,
) -> Response:
    """
    Return the artifact's content with this media type, disposition and headers; 404 when it does not exist.

    `name`: what the browser saves it as; None: the key's own.
    """
    name = name or PurePosixPath(key).name
    if isinstance(store, LocalArtifactStore):
        path = store.path_for(key)
        if not path.is_file():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found")
        if as_stored or not _compressed(path, key):
            return FileResponse(
                path, filename=name, media_type=media, headers=headers, content_disposition_type=disposition
            )
    try:
        body = store.open(key)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found") from None

    async def chunks() -> AsyncIterator[bytes]:
        try:
            content = body if as_stored else await asyncio.to_thread(decompressed, key, body)
            while data := await asyncio.to_thread(content.read, READ_CHUNK):
                yield data
        finally:
            body.close()

    headers = {
        **headers,
        "Content-Disposition": f"{disposition}; filename*=utf-8''{quote(name)}",
    }  # quoted: a header holds no other character
    return StreamingResponse(chunks(), media_type=media, headers=headers)


def _compressed(path: Path, key: str) -> bool:
    if not is_text(key):
        return False
    with path.open("rb") as f:
        return f.read(len(GZIP_MAGIC)) == GZIP_MAGIC


@router.post("/artifact-urls", dependencies=[RUNNER, runner(run=True)], response_model=ArtifactUrl)
async def presign_artifact(body: ArtifactUrlRequest, request: Request, store: Store, session: Session) -> ArtifactUrl:
    """
    Presign a `GET` or `PUT` of one artifact of the caller's own pool's runs.

    Another pool's run, or a key outside `runs/`, is refused (403). Send the request to `url` without the pool token:
    the URL is its own credential.
    """
    key = _key(body.key)
    await require_artifact_pool(request, session, key)
    seconds = request.app.state.settings.artifact_store.presign_seconds
    expires_at = datetime.now(UTC) + timedelta(seconds=seconds)
    url = await asyncio.to_thread(store.presign, body.method, key, seconds)
    if url.startswith("/"):  # the local store's: the API's own `/presigned` route
        url = str(request.base_url).rstrip("/") + url
    return ArtifactUrl(url=url, method=body.method, expires_at=expires_at)


@router.post("/artifact-writes", dependencies=[RUNNER, runner(run=True)], response_model=ArtifactWritten)
async def artifact_written(body: ArtifactWrite, request: Request, session: Session) -> ArtifactWritten:
    """
    Wake the output streams reading a running step's `output.log`, `transcript.jsonl` or `events.jsonl` now.

    Sent by a runner after a presigned upload of it: on S3 the API never sees that upload, and a stream would find it
    only at its slow fallback look. Stores nothing. Another pool's run is refused (403), any other file (400).

    `followed` tells whether a stream of this API process follows any of the step's live outputs.
    """
    key = _live_key(body.key)
    await require_artifact_pool(request, session, key)
    broker: Broker = request.app.state.broker
    broker.touch(key)
    step = PurePosixPath(key).parent
    return ArtifactWritten(followed=broker.watched(*(str(step / name) for name in LIVE_NAMES)))


@router.put("/artifacts/{key:path}", dependencies=[RUNNER, runner(run=True)], status_code=status.HTTP_204_NO_CONTENT)
async def put_artifact(key: str, request: Request, store: Store, session: Session) -> Response:
    _key(key)  # 400 on a bad key before reading the body
    await require_artifact_pool(request, session, key)
    await store.put_stream(key, request.stream())
    request.app.state.broker.touch(key)  # wakes the output streams reading it
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/artifacts/{key:path}", dependencies=[USER, project("read", by_artifact(), anonymous=True)])
async def get_artifact(key: str, store: Store) -> Response:
    return await asyncio.to_thread(file_response, store, _key(key))
