"""
GitHub Actions OIDC tokens (`docs/spec/github-runners.md`, GitHub runners: Credentials).

A GitHub runners job asks GitHub for an OIDC token with fact's audience and exchanges it at the API for its run's
credentials. `GitHubOidcVerifier.verify` checks what GitHub vouches for: the signature against GitHub's JWKS
(`https://token.actions.githubusercontent.com/.well-known/jwks`), the issuer, fact's audience and the expiry, and
returns the claims the API then matches against the run (`repository`, `job_workflow_ref`, `run_id`), or, for fact's
own deploy job, against the repository, ref and GitHub environment it is deployed from (`ref`, `environment`). The key
set is
kept in this process; a token signed with a key it does not hold fetches it again, at most once per
`REFRESH_INTERVAL`. Never log a token.
"""

import time
from dataclasses import dataclass

import httpx
import jwt
from fact.core.logging import get_logger

ISSUER = "https://token.actions.githubusercontent.com"
JWKS_URL = f"{ISSUER}/.well-known/jwks"
ALGORITHMS = ["RS256"]
REFRESH_INTERVAL = 60.0
FETCH_TIMEOUT = 10.0
LEEWAY = 30.0  # seconds of clock skew between GitHub and this host
REQUIRED = ["exp", "iat", "iss", "aud", "repository", "job_workflow_ref", "run_id"]

log = get_logger(__name__)


class InvalidOidcTokenError(Exception):
    """Not a valid GitHub Actions OIDC token for fact: badly signed, expired, another issuer or audience."""


@dataclass(frozen=True)
class GitHubJob:
    """What a verified token says of the job: its repository, the workflow file and ref it runs, its Actions run."""

    repository: str  # `owner/repo`
    job_workflow_ref: str  # `owner/repo/.github/workflows/<file>@refs/heads/<branch>`
    run_id: int  # the Actions workflow run
    ref: str = ""  # the git ref the workflow run is for: `refs/heads/main`
    environment: str = ""  # the job's GitHub environment, "" for a job that names none


def is_github_oidc(token: str) -> bool:
    """Whether the token claims GitHub Actions as its issuer (unverified: only to pick the verifier)."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return False
    return isinstance(claims, dict) and claims.get("iss") == ISSUER


class GitHubOidcVerifier:
    def __init__(self, audience: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.audience = audience
        self._transport = transport  # tests serve a test JWKS
        self._keys: jwt.PyJWKSet | None = None
        self._fetched_at = 0.0

    async def _fetch(self) -> jwt.PyJWKSet:
        async with httpx.AsyncClient(transport=self._transport, timeout=FETCH_TIMEOUT) as client:
            response = await client.get(JWKS_URL)
            response.raise_for_status()
        self._fetched_at = time.monotonic()
        self._keys = jwt.PyJWKSet.from_dict(response.json())
        return self._keys

    async def _key(self, kid: str) -> jwt.PyJWK:
        keys = self._keys
        stale = time.monotonic() - self._fetched_at >= REFRESH_INTERVAL
        if keys is None or (kid not in {k.key_id for k in keys.keys} and stale):
            try:
                keys = await self._fetch()
            except (httpx.HTTPError, jwt.PyJWTError, ValueError) as exc:
                log.warning("github_oidc_jwks_unavailable", url=JWKS_URL, error=str(exc))
                if keys is None:
                    raise InvalidOidcTokenError from exc
        for key in keys.keys:
            if key.key_id == kid:
                return key
        raise InvalidOidcTokenError

    async def verify(self, token: str) -> GitHubJob:
        """Return the job the token is of; raise `InvalidOidcTokenError` unless it is valid for fact now."""
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError as exc:
            raise InvalidOidcTokenError from exc
        if not isinstance(kid, str):
            raise InvalidOidcTokenError
        key = await self._key(kid)
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience=self.audience,
                issuer=ISSUER,
                leeway=LEEWAY,
                options={"require": REQUIRED},
            )
            return GitHubJob(
                str(claims["repository"]),
                str(claims["job_workflow_ref"]),
                int(claims["run_id"]),
                ref=str(claims.get("ref") or ""),
                environment=str(claims.get("environment") or ""),
            )
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise InvalidOidcTokenError from exc
