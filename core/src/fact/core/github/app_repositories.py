"""
The repositories the fact GitHub App reaches: every one, whether one is public, and the token that reads links in several.

`GitHubAppRepositories` is a mixin of `fact.core.github.app.GitHubApp`, which provides `app_jwt`, `api_client`,
`installation_token` and the minting.
"""

from collections.abc import Collection
from typing import TYPE_CHECKING

import httpx
from fact.core.github.app_models import InstallationToken, split_full_name
from fact.core.github.client import GitHubError
from fact.core.github.pages import GitHubListTooLongError, pages
from fact.core.logging import get_logger

if TYPE_CHECKING:
    from fact.core.github.app import GitHubApp

log = get_logger(__name__)

# what reading issues with their links needs: a `Depends on` may name a PR
LINK_READS = {"issues": "read", "metadata": "read", "pull_requests": "read"}
MAX_TOKEN_REPOSITORIES = 500  # GitHub's most repositories named for one token
_UNPROCESSABLE = 422  # how GitHub refuses a token naming a repository the installation does not reach


class GitHubAppRepositories:
    async def links_token(self: GitHubApp, full_name: str, others: Collection[str]) -> InstallationToken:
        """
        Return a read-only token for `owner/repo` that also reaches those of `others` in its App installation.

        GitHub shows a token only the linked issues of the repositories it reaches. An installation covers one account,
        so the others are those of the same owner; one the App no longer reaches is left out and logged. Reused as
        `repositories_token`'s is, under the repositories asked for.
        """
        owner = split_full_name(full_name)[0].lower()
        same = {
            o.lower(): o for o in others if split_full_name(o)[0].lower() == owner and o.lower() != full_name.lower()
        }
        found = [same[key] for key in sorted(same)]
        names = [full_name, *found[: MAX_TOKEN_REPOSITORIES - 1]]
        if len(found) >= MAX_TOKEN_REPOSITORIES:  # their links read as hidden, which holds a task and never starts it
            log.warning("github links token cut", repo=full_name, left_out=found[MAX_TOKEN_REPOSITORIES - 1 :])
        return await self._minted_once(f"links|{','.join(names).lower()}", lambda: self._mint_links(names))

    async def _mint_links(self: GitHubApp, names: list[str]) -> InstallationToken:
        """Mint the token for `names`, the first one's installation deciding which of the others it reaches."""
        installation = await self.installation(names[0])
        try:
            return await self._mint_in(installation, names, LINK_READS)
        except GitHubError as exc:
            if exc.status_code != _UNPROCESSABLE or len(names) == 1:
                raise
        reached = {name.lower() for name in await self._installation_repositories(installation.id)}
        kept = [names[0], *(name for name in names[1:] if name.lower() in reached)]
        log.warning("github links token narrowed", repo=names[0], unreachable=sorted(set(names) - set(kept)))
        return await self._mint_in(installation, kept, LINK_READS)

    async def is_public(self: GitHubApp, full_name: str) -> bool:
        """
        Read now whether `owner/repo` is public on GitHub, through an installation token for it; nothing is cached.

        `GitHubError` (or an `httpx.HTTPError`) when the App cannot read it.
        """
        owner, repo = split_full_name(full_name)
        token = await self.installation_token(full_name)
        async with self.api_client(token.token) as client:
            body = (await client.get(f"/repos/{owner}/{repo}")).json()
        return body.get("private") is False and body.get("visibility", "public") == "public"

    async def reachable_repositories(self: GitHubApp) -> list[str]:
        """
        List every repository the App can reach, `owner/repo` sorted case-insensitively, across its installations.

        Each installation is listed with a token of its own, minted for this listing with only metadata read. An
        installation that cannot be listed (suspended, its token refused, or its list over the limit) is logged and
        skipped; the first one's error is raised only when every installation fails.
        """
        async with self.api_client(self.app_jwt()) as client:
            installations = await pages(client, "/app/installations")
        names: list[str] = []
        failures: list[GitHubError | GitHubListTooLongError | httpx.HTTPError] = []
        for installation in installations:
            try:
                names += await self._installation_repositories(installation["id"])
            except (GitHubError, GitHubListTooLongError, httpx.HTTPError) as exc:
                log.warning("github installation not listed", installation_id=installation["id"], error=str(exc))
                failures.append(exc)
        if failures and len(failures) == len(installations):
            raise failures[0]
        return sorted(set(names), key=str.lower)

    async def _installation_repositories(self: GitHubApp, installation_id: int) -> list[str]:
        async with self.api_client(self.app_jwt()) as client:
            body = {"permissions": {"metadata": "read"}}
            answer = (await client.post(f"/app/installations/{installation_id}/access_tokens", json=body)).json()
        async with self.api_client(answer["token"]) as client:
            return [r["full_name"] for r in await pages(client, "/installation/repositories", key="repositories")]
