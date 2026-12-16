"""`GET /version` (`public`, like `/health`; read-only): the API's version, for the workers following it and the UI's version line, and where the UI and runners report (`telemetry`) and runners reach Temporal (`temporal`)."""

from typing import Annotated

from fact.api.auth import PUBLIC
from fact.api.auth.policy import public
from fact.api.deps import get_session
from fact.api.factory_versions import VersionOut, version
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[PUBLIC, public()])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/version")
async def get_version(request: Request, session: Session) -> VersionOut:
    """Return the API's fact version and factory SHA, every version with open runs, oldest first, its telemetry and public Temporal."""
    sha, fact_version = request.app.state.factory_version
    demo = getattr(request.app.state, "demo", None)  # set by the demo's server alone (`fact.api.demo`)
    return await version(session, sha, fact_version, request.app.state.settings, demo)
