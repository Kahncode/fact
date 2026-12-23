"""
fact's docs for agents, as plain Markdown (`public`, like `/health`; `docs/spec/site.md`, Docs; `fact.core.agent_docs`).

`GET /docs/agents/<version>/` answers the index and `GET /docs/agents/<version>/<page>` each page, for the version this
factory runs: from disk, with no database read for a request without a credential, and cached for good, since the
address changes with the pages. The factory keeps no other version's: fact's version alone (`/docs/agents/0.28.0/`)
redirects to the current address, and any other answers 404 naming it, so an agent on an old prompt finds the docs that
match. Neither is cached.
"""

from http import HTTPStatus

from fact.api.auth import PUBLIC
from fact.api.auth.policy import public
from fact.core.agent_docs import AGENT_DOCS_PATH, INDEX, PAGES_DIR, AgentPage, docs_url, docs_version
from fact.core.version import VERSION
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response

# not in the OpenAPI schema: they are files, not part of the API's contract
router = APIRouter(prefix=AGENT_DOCS_PATH, dependencies=[PUBLIC, public()], include_in_schema=False)

IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}
NO_STORE = {"Cache-Control": "no-store"}
MARKDOWN = "text/markdown; charset=utf-8"


@router.get("/{version}/")
async def get_index(version: str, request: Request) -> Response:
    """Return the index, which links every page."""
    return _answer(request, version, INDEX)


@router.get("/{version}/{page}")
async def get_page(version: str, page: str, request: Request) -> Response:
    """Return one page of `AgentPage`."""
    return _answer(request, version, page)


def _answer(request: Request, version: str, page: str) -> Response:
    listed = page == INDEX or page in AgentPage  # never a path of the request's own
    if listed and version == docs_version():
        return FileResponse(PAGES_DIR / page, media_type=MARKDOWN, headers=IMMUTABLE)
    if listed and version == VERSION:
        return RedirectResponse(f"{AGENT_DOCS_PATH}/{docs_version()}/{page}", headers=NO_STORE)
    text = f"No such page. This factory's docs for agents are at {docs_url(request.app.state.settings)}\n"
    return PlainTextResponse(text, HTTPStatus.NOT_FOUND, headers=NO_STORE)
