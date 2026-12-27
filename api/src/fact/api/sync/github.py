"""A sync pass's GitHub client for one repository: its installation token, with each answer's rate budget recorded."""

from collections.abc import AsyncGenerator, Collection
from contextlib import asynccontextmanager

import httpx
from fact.api.sync.budget import Budgets
from fact.core.github.app import GitHubApp


@asynccontextmanager
async def repo_client(
    app: GitHubApp, repo: str, budgets: Budgets, links: Collection[str] | None = None
) -> AsyncGenerator[httpx.AsyncClient]:
    """Open the client; with `links`, the repositories issues' links are read in, its token reads those too."""
    token = await (app.installation_token(repo) if links is None else app.links_token(repo, links))
    async with app.api_client(token.token) as client:
        client.event_hooks["response"].insert(0, budgets.hook(repo))  # before the hook raising on errors
        yield client
