"""
The repositories the fact GitHub App reaches: every one across its installations, and whether one is public.

`GitHubAppRepositories` is a mixin of `fact.core.github.app.GitHubApp`, which provides `app_jwt`, `api_client` and
`installation_token`.
"""

from collections.abc import Callable, Coroutine
from typing import Any

import httpx
from fact.core.github.app_models import InstallationToken, split_full_name
from fact.core.github.client import GitHubError
from fact.core.logging import get_logger

PAGE_SIZE = 100  # GitHub's largest page

log = get_logger(__name__)


class GitHubAppRepositories:
    app_jwt: Callable[[], str]
    api_client: Callable[..., httpx.AsyncClient]
    installation_token: Callable[[str], Coroutine[Any, Any, InstallationToken]]

    async def is_public(self, full_name: str) -> bool:
        """
        Read now whether `owner/repo` is public on GitHub, through an installation token for it; nothing is cached.

        `GitHubError` (or an `httpx.HTTPError`) when the App cannot read it.
        """
        owner, repo = split_full_name(full_name)
        token = await self.installation_token(full_name)
        async with self.api_client(token.token) as client:
            body = (await client.get(f"/repos/{owner}/{repo}")).json()
        return body.get("private") is False and body.get("visibility", "public") == "public"

    async def reachable_repositories(self) -> list[str]:
        """
        List every repository the App can reach, `owner/repo` sorted case-insensitively, across its installations.

        Each installation is listed with a token of its own, minted for this listing with only metadata read. An
        installation that cannot be listed (suspended, or its token refused) is logged and skipped; `GitHubError`
        only when every installation fails.
        """
        async with self.api_client(self.app_jwt()) as client:
            installations = await _pages(client, "/app/installations", None)
        names: list[str] = []
        failures: list[GitHubError | httpx.HTTPError] = []
        for installation in installations:
            try:
                names += await self._installation_repositories(installation["id"])
            except (GitHubError, httpx.HTTPError) as exc:
                log.warning("github installation not listed", installation_id=installation["id"], error=str(exc))
                failures.append(exc)
        if failures and len(failures) == len(installations):
            raise failures[0]
        return sorted(set(names), key=str.lower)

    async def _installation_repositories(self, installation_id: int) -> list[str]:
        async with self.api_client(self.app_jwt()) as client:
            body = {"permissions": {"metadata": "read"}}
            answer = (await client.post(f"/app/installations/{installation_id}/access_tokens", json=body)).json()
        async with self.api_client(answer["token"]) as client:
            return [r["full_name"] for r in await _pages(client, "/installation/repositories", "repositories")]


async def _pages(client: httpx.AsyncClient, path: str, key: str | None) -> list[dict[str, Any]]:
    """GET every page of a GitHub list, its items at the top level or under `key`."""
    items: list[dict[str, Any]] = []
    page = 1
    while True:
        body = (await client.get(path, params={"per_page": PAGE_SIZE, "page": page})).json()
        found = body if key is None else body[key]
        items += found
        if len(found) < PAGE_SIZE:
            return items
        page += 1
