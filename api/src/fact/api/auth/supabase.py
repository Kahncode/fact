"""
Supabase Auth JWTs, verified against the project's JWKS: signature, issuer, audience and expiry.

The UI signs in with Supabase and sends its access token once, to `POST /api/v1/auth/session`, which sets the session
cookie every later call uses (`fact.api.routers.session`). The key set is fetched from
`<url>/auth/v1/.well-known/jwks.json` and kept in this process (losing it only costs a fetch); a token signed with a
key it does not hold fetches it again, at most once per `REFRESH_INTERVAL`, so a rotated key is picked up.
"""

import time
from typing import Any

import httpx
import jwt
from fact.core.logging import get_logger
from fact.core.settings import SupabaseSettings

ALGORITHMS = ["ES256", "RS256"]  # Supabase's asymmetric signing keys; a shared HS256 secret is never accepted
REFRESH_INTERVAL = 60.0
FETCH_TIMEOUT = 10.0
LEEWAY = 30.0  # seconds of clock skew between Supabase and this host, on `iat`, `nbf` and `exp`

log = get_logger(__name__)


class InvalidJwtError(Exception):
    """The token is not a valid Supabase JWT of this project: badly signed, expired, another issuer or audience."""


class SupabaseVerifier:
    def __init__(self, url: str, audience: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        base = url.rstrip("/")
        self.issuer = f"{base}/auth/v1"
        self.jwks_url = f"{self.issuer}/.well-known/jwks.json"
        self.audience = audience
        self._transport = transport  # tests serve a test JWKS
        self._keys: jwt.PyJWKSet | None = None
        self._fetched_at = 0.0

    async def _fetch(self) -> jwt.PyJWKSet:
        async with httpx.AsyncClient(transport=self._transport, timeout=FETCH_TIMEOUT) as client:
            response = await client.get(self.jwks_url)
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
                log.warning("supabase_jwks_unavailable", url=self.jwks_url, error=str(exc))
                if keys is None:
                    raise InvalidJwtError from exc
        for key in keys.keys:
            if key.key_id == kid:
                return key
        raise InvalidJwtError

    async def verify(self, token: str) -> dict[str, Any]:
        """Return the token's claims; raise `InvalidJwtError` unless it is valid for this project now."""
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError as exc:
            raise InvalidJwtError from exc
        if not isinstance(kid, str):
            raise InvalidJwtError
        key = await self._key(kid)
        try:
            return jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience=self.audience,
                issuer=self.issuer,
                leeway=LEEWAY,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidJwtError from exc


def supabase_verifier(settings: SupabaseSettings) -> SupabaseVerifier | None:
    return SupabaseVerifier(settings.url, settings.audience) if settings.url else None
