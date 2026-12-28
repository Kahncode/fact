from fact.api.auth import PUBLIC
from fact.api.auth.policy import public
from fact.api.factory_health import FactoryHealth, factory_health
from fastapi import APIRouter, Request, Response, status

router = APIRouter(dependencies=[PUBLIC, public()])


@router.get("/health")
async def health() -> dict[str, str]:
    """Answer 200 while the API serves, whatever else is down: the deploy's check."""
    return {"status": "ok"}


@router.get("/health/factory", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": FactoryHealth}})
async def get_factory_health(request: Request, response: Response) -> FactoryHealth:
    """Say whether the database, Temporal and the task sync are up; 503 when one is down."""
    found = await factory_health(request.app.state)
    if not found.up:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return found
