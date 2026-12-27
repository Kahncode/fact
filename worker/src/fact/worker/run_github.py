"""
A runner's GitHub access, through the API (`docs/spec/secrets.md`, Credentials stay where they belong).

A runner holds no App key: each token its commands need comes from `POST /api/v1/runner/runs/{id}/github-token`,
narrowed to the run's repositories, `read` for every command and `write` for the push alone, `control` and `merge` for a
project run's control activities (`fact.core.github.run_access`, `fact.worker.run_scope.RunScopedGitHub`), and its
clones commit as the App's bot user from `GET /api/v1/runner/github-identity`.
`ApiGitHub` reuses any token but a write one until `REFRESH_MARGIN` before it expires; that cache is process-local and only saves
calls. A write token is asked for each push and never reused: the push revokes it as soon as it ends (`revoke`, with
the token itself on GitHub's API, so a token caught in the sandbox is worth nothing afterwards).
Tokens travel in a command's environment, never in an activity's input or result, so none reaches Temporal. Every
token it gave stays in `held()` until it expires, so the runner scrubs it from what it uploads (`fact.core.secrets`).
`held_tokens(run_id)` lists the read tokens it gave one run, the ones that run's sandbox may have seen: the check
before a push looks for those, and never mints one.
`api_github` asks the API once at startup: with no GitHub App there (503 on the identity), the runner gets no
`RunGitHub`, and its commands and pushes run without a token, as for a local bare remote. A token the API refuses for
good (403: another pool's run or a repository outside it; 409: an ended run) raises a non-retryable `ApplicationError`.
"""

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Protocol

import httpx
from fact.core.api_paths import api_path
from fact.core.github.client import revoke_token
from fact.core.github.run_access import Access
from fact.core.logging import get_logger
from temporalio.exceptions import ApplicationError

GITHUB_API_URL = "https://api.github.com"
REFRESH_MARGIN = timedelta(minutes=5)  # GitHub's installation tokens last an hour
REFUSED = frozenset({HTTPStatus.FORBIDDEN, HTTPStatus.CONFLICT})  # never granted on a retry
GRANT_REFUSED = "GitHubTokenRefused"  # the error type of a token the API refused for good
log = get_logger(__name__)


class RunGitHub(Protocol):
    """What a runner asks for GitHub: a run's token, and the identity its commits carry."""

    async def token(self, run_id: str, repositories: Sequence[str], access: Access) -> str: ...

    async def identity(self) -> tuple[str, str]: ...

    def held(self) -> dict[str, str]:
        """Every token it gave that may still work, by name: scrubbed from what the runner uploads."""
        ...

    def held_tokens(self, run_id: str) -> list[str]:
        """Return the read tokens it gave for `run_id` that may still work, which its commands held; mint none."""
        ...

    async def revoke(self, token: str) -> None:
        """Revoke a token it gave; `GitHubError` or `httpx.HTTPError` when GitHub does not confirm it."""
        ...


@dataclass(frozen=True)
class _Token:
    value: str = field(repr=False)
    expires_at: datetime
    run_id: str = ""
    access: Access = "read"


class ApiGitHub:
    """`RunGitHub` from the factory API, with the runner's credential (`fact.worker.client.api_http`)."""

    def __init__(  # noqa: PLR0913 - the cache's scope and GitHub's, all keyword-only but the clock
        self,
        http: httpx.AsyncClient,
        api_url: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        github_api_url: str = GITHUB_API_URL,
        github_transport: httpx.AsyncBaseTransport | None = None,
        cache_scope: Callable[[], Hashable] = lambda: None,
    ) -> None:
        self._http, self._base, self._clock = http, api_path(api_url), clock
        self._github_api_url, self._github_transport = github_api_url, github_transport
        # who asks, part of a cached token's key (`fact.worker.run_scope.scoped_github`)
        self._cache_scope = cache_scope
        self._tokens: dict[tuple[Hashable, str, Access, tuple[str, ...]], _Token] = {}
        self._identity: tuple[str, str] | None = None
        self._given: dict[str, _Token] = {}  # name -> every token handed out, read or write, until it expires

    def __repr__(self) -> str:
        """Name the API, never a token."""
        return f"ApiGitHub({self._base!r})"

    async def token(self, run_id: str, repositories: Sequence[str], access: Access) -> str:
        """
        Return a token for the run's `repositories` with `access`: reused while fresh, but a write one always new.

        A refusal that never passes (403, 409) raises a non-retryable `ApplicationError`; any other failure
        `httpx.HTTPStatusError`, for the caller's retry policy.
        """
        return (await self.grant(run_id, repositories, access))[0]

    async def grant(self, run_id: str, repositories: Sequence[str], access: Access) -> tuple[str, datetime]:
        """Return `token`'s token with when it expires."""
        names = sorted({name.lower(): name for name in repositories}.values(), key=str.lower)
        key = (self._cache_scope(), run_id, access, tuple(names))
        cached = self._tokens.get(key) if access != "write" else None
        if cached is not None and cached.expires_at - REFRESH_MARGIN > self._clock():
            return cached.value, cached.expires_at
        body = {"access": access, "repositories": names}
        response = await self._http.post(f"{self._base}/runner/runs/{run_id}/github-token", json=body)
        if response.status_code in REFUSED:
            msg = f"the API refused a GitHub token for run {run_id} ({response.status_code}): {_detail(response)}"
            raise ApplicationError(msg, type=GRANT_REFUSED, non_retryable=True)
        response.raise_for_status()
        answer = response.json()
        token = _Token(answer["token"], datetime.fromisoformat(answer["expires_at"]), run_id, access)
        now = self._clock()
        self._given = {name: t for name, t in self._given.items() if t.expires_at > now}
        self._given[f"GitHub {access} token for run {run_id} ({len(self._given) + 1})"] = token
        if access == "write":  # revoked when its push ends: never handed out twice
            return token.value, token.expires_at
        self._tokens = {k: t for k, t in self._tokens.items() if t.expires_at > now}  # ended runs' go
        self._tokens[key] = token
        return token.value, token.expires_at

    def held(self) -> dict[str, str]:
        """Every token it gave that has not expired, by name."""
        now = self._clock()
        return {name: t.value for name, t in self._given.items() if t.expires_at > now}

    def held_tokens(self, run_id: str) -> list[str]:
        """Return the read tokens it gave for `run_id` that have not expired; asks the API for none."""
        now = self._clock()
        given = self._given.values()
        return [t.value for t in given if t.run_id == run_id and t.access == "read" and t.expires_at > now]

    async def identity(self) -> tuple[str, str]:
        """Return the App's bot user's name and email, read once."""
        if self._identity is None:
            response = await self._http.get(f"{self._base}/runner/github-identity")
            response.raise_for_status()
            answer = response.json()
            self._identity = (answer["name"], answer["email"])
        return self._identity

    async def revoke(self, token: str) -> None:
        """Revoke `token` on GitHub with the token itself; never through the API, which holds no copy of it."""
        await revoke_token(token, api_url=self._github_api_url, transport=self._github_transport)


async def api_github(http: httpx.AsyncClient, api_url: str, github_api_url: str = GITHUB_API_URL) -> ApiGitHub | None:
    """Return the runner's `ApiGitHub`, or None when the API has no GitHub App (503 on the identity)."""
    github = ApiGitHub(http, api_url, github_api_url=github_api_url)
    try:
        await github.identity()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != HTTPStatus.SERVICE_UNAVAILABLE:
            return github  # an App the API holds but cannot read now: tokens may still come
        log.warning("runner_without_github", detail=_detail(exc.response))
        return None
    return github


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", response.text))
    except ValueError:
        return response.text
