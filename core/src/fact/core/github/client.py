"""
Thin `httpx.AsyncClient` factory for the GitHub REST API, with readable errors for 401, 403 and 404.

Every write it sends is scrubbed of secrets first (`fact.core.github.scrubbing`).
"""

import re
import time
from datetime import timedelta

import httpx
from fact.core.github.scrubbing import ScrubbingClient

API_VERSION = "2022-11-28"
DEFAULT_TIMEOUT_S = 30.0
_MESSAGE_LIMIT = 300


_RATE_LIMIT_STATUSES = (403, 429)
_RATE_LIMIT_MESSAGE = re.compile(r"rate limit", re.IGNORECASE)


class GitHubError(Exception):
    """
    A GitHub API call failed. `status_code` is the HTTP status; the message never carries credentials.

    An error built from a response (`error_for`) also keeps what tells a rate limit: GitHub's `Retry-After` (seconds),
    `X-RateLimit-Remaining` and `X-RateLimit-Reset` (epoch seconds), and its own message. A secondary rate limit is a
    403 (sometimes a 429) with `Retry-After` or a message naming it; a primary one has `X-RateLimit-Remaining: 0`.
    """

    def __init__(  # noqa: PLR0913 - the headers a rate limit is told by
        self,
        message: str,
        status_code: int | None = None,
        *,
        github_message: str = "",
        retry_after: str | None = None,
        rate_limit_remaining: str | None = None,
        rate_limit_reset: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.github_message = github_message
        self.retry_after = retry_after
        self.rate_limit_remaining = rate_limit_remaining
        self.rate_limit_reset = rate_limit_reset

    @property
    def rate_limited(self) -> bool:
        """Whether GitHub refused for a rate limit, primary or secondary, rather than for good (a plain 403)."""
        if self.status_code not in _RATE_LIMIT_STATUSES:
            return False
        return (
            self.retry_after is not None
            or (self.rate_limit_remaining or "").strip() == "0"
            or bool(_RATE_LIMIT_MESSAGE.search(self.github_message))
        )

    def retry_delay(self, now: float | None = None) -> timedelta | None:
        """
        How long GitHub asks to wait before trying again: `Retry-After`, else the reset of a spent primary limit.

        None when it says neither; `now` (epoch seconds) defaults to the clock.
        """
        if self.retry_after is not None:
            try:
                return timedelta(seconds=max(0.0, float(self.retry_after)))
            except ValueError:
                pass  # an HTTP date: GitHub sends seconds, so fall back to the reset time
        if (self.rate_limit_remaining or "").strip() == "0" and self.rate_limit_reset:
            try:
                reset = float(self.rate_limit_reset)
            except ValueError:
                return None
            return timedelta(seconds=max(0.0, reset - (time.time() if now is None else now)))
        return None


class GitHubAuthError(GitHubError):
    """401: the App JWT or installation token was rejected."""


class GitHubForbiddenError(GitHubError):
    """403: missing permission, or a rate limit."""


class GitHubNotFoundError(GitHubError):
    """404: the resource does not exist, or the App cannot see it."""


_HINTS: dict[int, tuple[type[GitHubError], str]] = {
    401: (GitHubAuthError, "GitHub rejected the credentials; check the App ID, the private key and the clock"),
    403: (GitHubForbiddenError, "GitHub refused the request; the App lacks a permission, or a rate limit was hit"),
    404: (GitHubNotFoundError, "GitHub found nothing; check the name and that the App is installed on it"),
}


def _github_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:_MESSAGE_LIMIT]
    message = body.get("message") if isinstance(body, dict) else None
    return str(message)[:_MESSAGE_LIMIT] if message else ""


def error_for(response: httpx.Response) -> GitHubError:
    """
    Build the exception for an error response. Its message uses the method, URL and GitHub's message, never headers.

    It keeps the rate limit headers apart (`GitHubError.rate_limited`), none of which is a credential.
    """
    request = response.request
    cls, hint = _HINTS.get(response.status_code, (GitHubError, "GitHub request failed"))
    detail = _github_message(response)
    message = f"{hint} ({response.status_code} on {request.method} {request.url.path})"
    if detail:
        message += f": {detail}"
    headers = response.headers
    return cls(
        message,
        response.status_code,
        github_message=detail,
        retry_after=headers.get("retry-after"),
        rate_limit_remaining=headers.get("x-ratelimit-remaining"),
        rate_limit_reset=headers.get("x-ratelimit-reset"),
    )


async def _raise_on_error(response: httpx.Response) -> None:
    if response.is_error:
        await response.aread()
        raise error_for(response)


def github_client(
    token: str | None,
    *,
    api_url: str,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> httpx.AsyncClient:
    """
    Async client rooted at `api_url`, sending `token` (App JWT or installation token) as a bearer token.

    `token=None` makes unauthenticated calls. Any 4xx or 5xx response raises a `GitHubError` subclass. The JSON body
    of every write (POST, PATCH, PUT) is scrubbed of secrets before it is sent (`fact.core.github.scrubbing`), the
    process's held secrets and `token` among them; a body that cannot be scanned raises `SecretsError`, unsent.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": API_VERSION,
        "User-Agent": "fact",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return ScrubbingClient(
        token=token,
        base_url=api_url.rstrip("/"),
        headers=headers,
        transport=transport,
        timeout=timeout,
        follow_redirects=True,  # renamed repositories answer 301; httpx drops auth on cross-origin hops
        event_hooks={"response": [_raise_on_error]},
    )


async def revoke_token(token: str, *, api_url: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
    """
    Revoke an installation token with the token itself (`DELETE /installation/token`): GitHub refuses it from then on.

    A refusal raises a `GitHubError` subclass, an unreachable GitHub an `httpx.HTTPError`.
    """
    async with github_client(token, api_url=api_url, transport=transport) as client:
        await client.delete("/installation/token")
