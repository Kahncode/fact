"""The docs for agents of the running version, served as Markdown to anyone (`fact.api.routers.agent_docs`)."""

import re
from http import HTTPStatus

from fact.core.agent_docs import AgentPage, docs_version
from fact.core.version import VERSION
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


def _no_database() -> None:
    msg = "a doc for agents reads no database"
    raise AssertionError(msg)


async def test_every_listed_page_is_public_markdown_cached_for_good_and_read_from_disk(app: FastAPI) -> None:
    app.state.sessions = _no_database
    base = f"/docs/agents/{docs_version()}/"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://factory.test") as anonymous:
        index = await anonymous.get(base)
        for page, response in [("", index), *[(p, await anonymous.get(base + p)) for p in AgentPage]]:
            assert response.status_code == HTTPStatus.OK, page
            assert response.headers["content-type"] == "text/markdown; charset=utf-8"
            assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
            assert response.text.startswith("# "), page
    assert set(re.findall(r"\]\(([\w-]+\.md)\)", index.text)) == set(AgentPage)


async def test_another_versions_address_leads_to_this_ones_and_is_never_cached(client: AsyncClient) -> None:
    plain = await client.get(f"/docs/agents/{VERSION}/sdk.md")
    assert plain.headers["location"] == f"/docs/agents/{docs_version()}/sdk.md"
    for path in (f"0.1.0/{AgentPage.SDK}", f"{docs_version()}/nope.md", f"{docs_version()}/..%2Fagent_docs.py"):
        missing = await client.get(f"/docs/agents/{path}")
        assert missing.status_code == HTTPStatus.NOT_FOUND
        assert missing.headers.get("cache-control") != "public, max-age=31536000, immutable"
    old = await client.get("/docs/agents/0.1.0/")
    assert f"/docs/agents/{docs_version()}/" in old.text  # an agent on an old prompt finds the docs that match
