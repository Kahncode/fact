"""
What GitHub access code needs from whoever holds the credentials: a token per repository, a client, the App's slug.

`GitHubApp` is one (the API's and the factory project's: the App key); a project run's control activities get another
from the worker (`fact.worker.run_scope.RunScopedGitHub`), whose tokens the API mints for that run alone, narrowed to
its project's repositories (`docs/spec/project-isolation.md`, A project's control activities use the project's
credentials). Code that only reads and writes a repository (the task sources, the control activities) takes a
`GitHubAccess`.
"""

from typing import Protocol

import httpx
from fact.core.github.app_models import AppInfo, InstallationToken
from fact.core.github.etags import ETagCache


class GitHubAccess(Protocol):
    async def installation_token(self, full_name: str) -> InstallationToken:
        """Return a token reaching `owner/repo`, reused while fresh."""
        ...

    def api_client(self, token: str | None, etags: ETagCache | None = None) -> httpx.AsyncClient:
        """Return a GitHub API client authenticated with `token`, conditional GETs with `etags`."""
        ...

    async def app_info(self) -> AppInfo:
        """Return the App's slug and name (its bot user is `<slug>[bot]`)."""
        ...
