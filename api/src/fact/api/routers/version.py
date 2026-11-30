"""`GET /version` (`runner`: a pool token or the service token): the API's version, for the workers following it."""

from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.deps import get_session
from fact.api.factory_versions import VersionOut, version
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/version")
async def get_version(request: Request, session: Session) -> VersionOut:
    """Return the API's fact version and factory SHA, and every version with open runs, oldest first."""
    sha, fact_version = request.app.state.factory_version
    return await version(session, sha, fact_version)
