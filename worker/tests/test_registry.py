"""The worker's project registry: an onboarding project is not served until it is active."""

import httpx
from fact.worker.registry import ApiRegistry

API = "http://api.test"


async def test_an_onboarding_project_is_not_loaded() -> None:
    listed = [
        {"name": "acme", "home_repo": "acme/home", "path": None, "status": "active"},
        {"name": "beta", "home_repo": "acme/beta", "path": None, "status": "onboarding"},
    ]
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json=listed))
    async with httpx.AsyncClient(transport=transport) as http:
        registry = ApiRegistry(http, API)
        assert [r.name for r in await registry.projects()] == ["acme"]
        assert await registry.get("beta") is None
