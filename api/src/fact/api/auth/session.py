"""
The browser's session cookie: signed, so it holds across API restarts with nothing stored.

Its value is `<expiry>.<nonce>.<identity>.<signature>`, the HMAC-SHA256 of `<expiry>.<nonce>.<identity>` under a key
derived from the provider's secret (locally `fact dev`'s token). `<identity>` is who signed in: their `users` id and
their account's (`users.supabase_id`: the Supabase JWT's `sub`, `local` for the local sign-in) and, with Supabase, their
name, email, avatar and provider (each field capped, so the cookie stays small), as base64url JSON. It is httpOnly,
`SameSite=Strict`, and `Secure` unless the API is reached on localhost. A write it authenticates must come with the
API's own `Origin`.

The signature and expiry only say the API issued it: a cookie is a person's session only while a `users` row has both
its ids (`fact.api.auth.viewer.with_access`), else it answers 401 like any credential that is not valid.
"""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import asdict, dataclass
from datetime import timedelta
from typing import Any

from fastapi import Request, Response

COOKIE = "fact_session"
LIFETIME = timedelta(days=30)
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
FIELD_MAX = 300  # characters of each identity field kept in the cookie


@dataclass(frozen=True)
class Identity:
    """
    Who a session cookie belongs to: their `users` id and account, and how the sign-in provider named them.

    The provider's fields are None locally; the account (`users.supabase_id`) is the row's own, so a cookie whose
    `users` id has since become another account's row (a recreated table) is never that account's session.
    """

    user_id: int | None = None
    supabase_id: str | None = None
    name: str | None = None
    email: str | None = None
    avatar_url: str | None = None
    provider: str | None = None

    @classmethod
    def from_claims(cls, claims: dict[str, Any]) -> Identity:
        """Read a Supabase JWT's identity claims: `user_metadata` (name, avatar), `email`, `app_metadata.provider`."""
        user = claims.get("user_metadata") or {}
        app = claims.get("app_metadata") or {}
        avatar = _text(user.get("avatar_url"))
        return cls(
            name=_text(user.get("full_name")) or _text(user.get("name")) or _text(user.get("user_name")),
            email=_text(claims.get("email")) or _text(user.get("email")),
            avatar_url=avatar if avatar and avatar.startswith("https://") else None,
            provider=_text(app.get("provider")),
        )

    def encode(self) -> str:
        fields = {key: value for key, value in asdict(self).items() if value is not None}
        if not fields:
            return ""
        raw = json.dumps(fields, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, value: str) -> Identity:
        if not value:
            return cls()
        try:
            fields = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        except binascii.Error, ValueError:
            return cls()
        if not isinstance(fields, dict):
            return cls()
        user_id = fields.get("user_id")
        return cls(
            user_id=user_id if isinstance(user_id, int) and not isinstance(user_id, bool) else None,
            **{key: _text(fields.get(key)) for key in ("supabase_id", "name", "email", "avatar_url", "provider")},
        )


def _text(value: object) -> str | None:
    return value.strip()[:FIELD_MAX] or None if isinstance(value, str) else None


class SessionSigner:
    def __init__(self, secret: str) -> None:
        self._key = hmac.new(secret.encode(), b"fact session cookie", hashlib.sha256).digest()

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()

    def issue(self, identity: Identity | None = None, now: float | None = None) -> str:
        expiry = int((now or time.time()) + LIFETIME.total_seconds())
        payload = f"{expiry}.{secrets.token_urlsafe(16)}.{(identity or Identity()).encode()}"
        return f"{payload}.{self._sign(payload)}"

    def read(self, value: str, now: float | None = None) -> Identity | None:
        """Return the cookie's identity, None unless it is validly signed and not expired."""
        payload, _, signature = value.rpartition(".")
        expiry, _, rest = payload.partition(".")
        if not expiry.isdigit() or not hmac.compare_digest(self._sign(payload), signature):
            return None
        if int(expiry) <= (now or time.time()):
            return None
        return Identity.decode(rest.partition(".")[2])


def set_cookie(response: Response, request: Request, value: str) -> None:
    secure = request.url.hostname not in LOCAL_HOSTS
    max_age = int(LIFETIME.total_seconds())
    response.set_cookie(COOKIE, value, max_age=max_age, httponly=True, secure=secure, samesite="strict", path="/")


def same_origin(request: Request) -> bool:
    """Whether the request's `Origin` is the host it was sent to (the API's, or the Vite proxy's, which keeps it)."""
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    return origin is not None and host is not None and origin in {f"http://{host}", f"https://{host}"}


def clear_cookie(response: Response, request: Request) -> None:
    """Delete the session cookie: the same name, path and attributes as `set_cookie`, already expired."""
    secure = request.url.hostname not in LOCAL_HOSTS
    response.delete_cookie(COOKIE, httponly=True, secure=secure, samesite="strict", path="/")
