"""`GET /versions`: the worker generations, their workers, versions and open runs, and the pins on disk (`fact versions`)."""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import factory_admin
from fact.api.deps import get_session
from fact.api.versions import VersionsOut, list_versions
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, factory_admin()])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/versions")
async def get_versions(request: Request, session: Session) -> VersionsOut:
    """List the worker generations, newest first, and the pins no generation uses."""
    state = request.app.state
    return await list_versions(state.settings, session, state.drainage)
