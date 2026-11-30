"""`GET /about` (`user`): the fact version and factory commit the API runs, for the UI's version line."""

from fact.api.auth import USER
from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/v1", dependencies=[USER])


class AboutOut(BaseModel):
    fact_version: str  # `fact.core.version.VERSION`
    factory_sha: str  # the commit the API runs (`FACT_FACTORY_SHA`, else its checkout's HEAD), or `unknown`


@router.get("/about")
async def get_about(request: Request) -> AboutOut:
    """Return the API's fact version and factory SHA."""
    sha, fact_version = request.app.state.factory_version
    return AboutOut(fact_version=fact_version, factory_sha=sha)
