"""
Temporal JWTs for runners (`connecting-a-runner.md`, How a runner connects): signed here, verified by Temporal.

The API signs each JWT with `temporal_jwt_key` (RS256) and publishes its public half as a JWKS
(`GET /api/v1/temporal/jwks`), which Temporal's JWT claim mapper reads from `TEMPORAL_JWKS_URL`. A JWT carries
`permissions: ["<namespace>:worker", ...]`, one for each namespace the caller's runs live in (its pools' projects'
and the factory's, `fact.core.temporal_namespaces`; the caller names them), which fact's authorizer lets poll and
complete activity tasks on `runner-*` and `past-cap-*` queues of that namespace only, and expires after `temporal.jwt_lifetime`: the runner asks for a new one before then. Its `sub` names who
asked (`pool:<pool>`, or `service` for the factory's own credential). Never log a JWT.
"""

import base64
import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from fact.core.settings import Settings

ALGORITHM = "RS256"
WORKER_ROLE = "worker"


class JwtKeyError(ValueError):
    """`temporal_jwt_key` is not an RSA private key in PEM."""


@dataclass(frozen=True)
class IssuedJwt:
    token: str = field(repr=False)
    expires_at: datetime


def _b64(number: int) -> str:
    raw = number.to_bytes((number.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


class TemporalJwtSigner:
    """Signs `<namespace>:worker` JWTs valid for `lifetime`; `kid` is a digest of the public key, so a new key has a new one."""

    def __init__(
        self,
        pem: str,
        lifetime: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        try:
            key = serialization.load_pem_private_key(pem.encode(), password=None)
        except (ValueError, TypeError) as exc:
            msg = "temporal_jwt_key is not a PEM private key"
            raise JwtKeyError(msg) from exc
        if not isinstance(key, RSAPrivateKey):
            msg = "temporal_jwt_key must be an RSA key (RS256)"
            raise JwtKeyError(msg)
        self._key, self._lifetime, self._clock = key, lifetime, clock
        public = key.public_key().public_numbers()
        self._jwk = {"kty": "RSA", "alg": ALGORITHM, "use": "sig", "n": _b64(public.n), "e": _b64(public.e)}
        self.kid = hashlib.sha256(f"{self._jwk['n']}.{self._jwk['e']}".encode()).hexdigest()[:16]

    def __repr__(self) -> str:
        """Name the key by its id, never its value."""
        return f"TemporalJwtSigner(kid={self.kid!r})"

    def jwks(self) -> dict[str, Any]:
        return {"keys": [{**self._jwk, "kid": self.kid}]}

    def issue(self, subject: str, namespaces: Iterable[str]) -> IssuedJwt:
        """Sign a JWT for `subject` reaching `namespaces` (each as `<namespace>:worker`) and nothing else."""
        now = self._clock()
        expires = now + self._lifetime
        claims = {
            "sub": subject,
            "permissions": [f"{namespace}:{WORKER_ROLE}" for namespace in sorted(set(namespaces))],
            "iat": int(now.timestamp()),
            "exp": int(expires.timestamp()),
        }
        token = jwt.encode(claims, self._key, algorithm=ALGORITHM, headers={"kid": self.kid})
        return IssuedJwt(token, datetime.fromtimestamp(int(expires.timestamp()), UTC))


def jwt_signer(settings: Settings) -> TemporalJwtSigner | None:
    """Return the API's signer, None without `temporal_jwt_key`; `JwtKeyError` for a key that is not one."""
    if settings.temporal_jwt_key is None:
        return None
    pem = settings.temporal_jwt_key.get_secret_value()
    if "\n" not in pem:  # pasted on one line with `\n` escapes, as the GitHub App key may be
        pem = pem.replace("\\n", "\n")
    return TemporalJwtSigner(pem, settings.temporal.jwt_lifetime)
