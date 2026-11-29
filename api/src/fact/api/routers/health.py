from fact.api.auth import PUBLIC
from fastapi import APIRouter

router = APIRouter(dependencies=[PUBLIC])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
