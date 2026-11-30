import asyncio
from pathlib import Path
from typing import Annotated

from fact.api.auth import RUNNER, USER
from fact.api.auth.scope import require_artifact_pool
from fact.api.deps import get_artifacts, get_session
from fact.core.artifacts import AppendOffsetError, InvalidArtifactKeyError, LocalArtifactStore
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Store = Annotated[LocalArtifactStore, Depends(get_artifacts)]
Session = Annotated[AsyncSession, Depends(get_session)]
TEXT_SUFFIXES = (".log", ".jsonl")
LIVE_NAMES = ("output.log", "transcript.jsonl")  # the files a running step appends to
MAX_CHUNK = 4 * 1024 * 1024


class ArtifactSize(BaseModel):
    """Bytes an artifact holds: where the next append starts, or a reader resumes (`Range: bytes=<size>-`)."""

    size: int


def _path(store: LocalArtifactStore, key: str) -> Path:
    try:
        return store.path_for(key)
    except InvalidArtifactKeyError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.put("/artifacts/{key:path}", dependencies=[RUNNER], status_code=status.HTTP_204_NO_CONTENT)
async def put_artifact(key: str, request: Request, store: Store, session: Session) -> Response:
    _path(store, key)  # 400 on a bad key before reading the body
    await require_artifact_pool(request, session, key)
    await store.put_stream(key, request.stream())
    request.app.state.broker.touch(key)  # wakes the output streams reading it
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/artifacts/{key:path}", dependencies=[USER])
async def get_artifact(key: str, store: Store) -> FileResponse:
    path = _path(store, key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found")
    # Artifact content is untrusted agent output: only logs are shown as text, everything else is a download.
    text = key.endswith(TEXT_SUFFIXES)
    return FileResponse(
        path,
        filename=path.name,
        media_type="text/plain; charset=utf-8" if text else "application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff"},
        content_disposition_type="inline" if text else "attachment",
    )


@router.patch(
    "/artifacts/{key:path}",
    dependencies=[RUNNER],
    response_model=ArtifactSize,
    responses={status.HTTP_409_CONFLICT: {"model": ArtifactSize, "description": "The offset is past the end"}},
)
async def append_artifact(
    key: str, request: Request, store: Store, session: Session, offset: Annotated[int, Query(ge=0)]
) -> ArtifactSize | JSONResponse:
    """
    Append the body to a running step's `output.log` or `transcript.jsonl` at byte `offset`; return the new size.

    Bytes already written are skipped, so a retried chunk is accepted and ignored. An offset past the end is refused
    (409, with the current size to resend from).
    """
    path = _path(store, key)
    if path.name not in LIVE_NAMES or not key.startswith("runs/"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Only a step's {' or '.join(LIVE_NAMES)} takes appends")
    await require_artifact_pool(request, session, key)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_CHUNK:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"A chunk is at most {MAX_CHUNK} bytes")
    try:
        size = await asyncio.to_thread(store.append, key, offset, bytes(data))
    except AppendOffsetError as exc:
        return JSONResponse({"detail": str(exc), "size": exc.size}, status_code=status.HTTP_409_CONFLICT)
    request.app.state.broker.touch(key)
    return ArtifactSize(size=size)


@router.head("/artifacts/{key:path}", dependencies=[RUNNER])
async def artifact_size(key: str, request: Request, store: Store, session: Session) -> Response:
    """Return the artifact's current size in `Content-Length`, for a reader to resume from; 404 when it does not exist."""
    path = _path(store, key)
    await require_artifact_pool(request, session, key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found")
    return Response(headers={"Content-Length": str(store.size(key))})
