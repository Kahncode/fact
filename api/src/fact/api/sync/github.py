"""A sync pass's GitHub client for one repository: its installation token, with each answer's rate budget recorded."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from fact.api.sync.budget import Budgets
from fact.core.github.app import GitHubApp


@asynccontextmanager
async def repo_client(app: GitHubApp, repo: str, budgets: Budgets) -> AsyncGenerator[httpx.AsyncClient]:
    token = await app.installation_token(repo)
    async with app.api_client(token.token) as client:
        client.event_hooks["response"].insert(0, budgets.hook(repo))  # before the hook raising on errors
        yield client
