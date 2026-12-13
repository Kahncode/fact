"""The worker's project registry: an onboarding project is not served until it is active; the pushes it records."""

import httpx
from fact.worker.config_heads import RecordedPushes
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


async def test_the_recorded_pushes_are_kept_for_the_projects_the_api_answers_them_for() -> None:
    pushes = {"home_sha": "a" * 40, "base_repo": "acme/shared", "base_ref": "v1", "base_sha": None}
    listed = [
        {"name": "acme", "home_repo": "acme/home", "path": None, "config_pushes": pushes},
        {"name": "off", "home_repo": "acme/off", "path": None, "config_pushes": None},  # webhooks off
    ]
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json=listed))
    async with httpx.AsyncClient(transport=transport) as http:
        registry = ApiRegistry(http, API, runner=True)
        await registry.projects()
    assert registry.pushes == {"acme": RecordedPushes("a" * 40, "acme/shared", "v1", None)}
