"""
A runner's GitHub access, through the API (`docs/spec/19-cloud.md`, Credentials stay where they belong).

A runner holds no App key: each token its commands need comes from `POST /api/v1/runner/runs/{id}/github-token`,
narrowed to the run's repositories, `read` for every command and `write` for the push alone
(`fact.core.github.run_access`), and its clones commit as the App's bot user from `GET /api/v1/runner/github-identity`.
`ApiGitHub` reuses a token until `REFRESH_MARGIN` before it expires; that cache is process-local and only saves calls.
Tokens travel in a command's environment, never in an activity's input or result, so none reaches Temporal.
`api_github` asks the API once at startup: with no GitHub App there (503 on the identity), the runner gets no
`RunGitHub`, and its commands and pushes run without a token, as for a local bare remote. A token the API refuses for
good (403: another pool's run or a repository outside it; 409: an ended run) raises a non-retryable `ApplicationError`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Protocol

import httpx
from fact.core.github.run_access import Access
from fact.core.logging import get_logger
from temporalio.exceptions import ApplicationError

API_PREFIX = "/api/v1"
REFRESH_MARGIN = timedelta(minutes=5)  # GitHub's installation tokens last an hour
REFUSED = frozenset({HTTPStatus.FORBIDDEN, HTTPStatus.CONFLICT})  # never granted on a retry
log = get_logger(__name__)


class RunGitHub(Protocol):
    """What a runner asks for GitHub: a run's token, and the identity its commits carry."""

    async def token(self, run_id: str, repositories: Sequence[str], access: Access) -> str: ...

    async def identity(self) -> tuple[str, str]: ...


@dataclass(frozen=True)
class _Token:
    value: str = field(repr=False)
    expires_at: datetime


class ApiGitHub:
    """`RunGitHub` from the factory API, with the runner's credential (`fact.worker.client.api_http`)."""

    def __init__(
        self, http: httpx.AsyncClient, api_url: str, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._http, self._base, self._clock = http, api_url.rstrip("/") + API_PREFIX, clock
        self._tokens: dict[tuple[str, Access, tuple[str, ...]], _Token] = {}
        self._identity: tuple[str, str] | None = None

    def __repr__(self) -> str:
        """Name the API, never a token."""
        return f"ApiGitHub({self._base!r})"

    async def token(self, run_id: str, repositories: Sequence[str], access: Access) -> str:
        """
        Return a token for the run's `repositories` with `access`.

        A refusal that never passes (403, 409) raises a non-retryable `ApplicationError`; any other failure
        `httpx.HTTPStatusError`, for the caller's retry policy.
        """
        names = sorted({name.lower(): name for name in repositories}.values(), key=str.lower)
        key = (run_id, access, tuple(names))
        cached = self._tokens.get(key)
        if cached is not None and cached.expires_at - REFRESH_MARGIN > self._clock():
            return cached.value
        body = {"access": access, "repositories": names}
        response = await self._http.post(f"{self._base}/runner/runs/{run_id}/github-token", json=body)
        if response.status_code in REFUSED:
            msg = f"the API refused a GitHub token for run {run_id} ({response.status_code}): {_detail(response)}"
            raise ApplicationError(msg, type="GitHubTokenRefused", non_retryable=True)
        response.raise_for_status()
        answer = response.json()
        token = _Token(answer["token"], datetime.fromisoformat(answer["expires_at"]))
        now = self._clock()
        self._tokens = {k: t for k, t in self._tokens.items() if t.expires_at > now}  # ended runs' go
        self._tokens[key] = token
        return token.value

    async def identity(self) -> tuple[str, str]:
        """Return the App's bot user's name and email, read once."""
        if self._identity is None:
            response = await self._http.get(f"{self._base}/runner/github-identity")
            response.raise_for_status()
            answer = response.json()
            self._identity = (answer["name"], answer["email"])
        return self._identity


async def api_github(http: httpx.AsyncClient, api_url: str) -> ApiGitHub | None:
    """Return the runner's `ApiGitHub`, or None when the API has no GitHub App (503 on the identity)."""
    github = ApiGitHub(http, api_url)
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
