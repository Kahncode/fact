"""
The local artifact store's presigned URLs (`fact.core.presign`): what Supabase Storage serves hosted, served here.

`POST /artifact-urls` issues them; the URL's signature is the only credential (the `presigned` class), so a runner
sends nothing of its own, as it does to S3. With the S3 store no URL of these is ever issued and every call is 401.
"""

import asyncio

from fact.api.auth import PRESIGNED
from fact.api.auth.policy import presigned
from fact.api.routers.artifacts import Store, file_response
from fastapi import APIRouter, Request, status
from fastapi.responses import Response

router = APIRouter(prefix="/api/v1", dependencies=[PRESIGNED, presigned()])


@router.put("/presigned/{key:path}", status_code=status.HTTP_204_NO_CONTENT)
async def put_presigned(key: str, request: Request, store: Store) -> Response:
    """Store the body as the artifact the URL names, replacing it whole, as sent: the runner scrubbed it, as for S3."""
    await store.put_stream(key, request.stream(), scrub=False)
    request.app.state.broker.touch(key)  # wakes the output streams reading it: a step's live output
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/presigned/{key:path}")
async def get_presigned(key: str, store: Store) -> Response:
    """Return the artifact the URL names; 404 when it does not exist."""
    return await asyncio.to_thread(file_response, store, key, as_stored=True)  # as S3 does: the runner decompresses
