from fact.api.auth import PUBLIC
from fact.api.auth.policy import public
from fastapi import APIRouter

router = APIRouter(dependencies=[PUBLIC, public()])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
