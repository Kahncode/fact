"""The worker's API client: every call carries `fact dev`'s token, so step reports and control calls authenticate."""

from fact.core.local_auth import ensure_local_token
from fact.core.settings import Settings
from fact.worker.client import api_http

TIMEOUT_S = 5.0


async def test_every_call_carries_the_local_token(settings: Settings) -> None:
    token = ensure_local_token(settings)
    async with api_http(settings, TIMEOUT_S) as http:
        assert http.headers["authorization"] == f"Bearer {token}"
