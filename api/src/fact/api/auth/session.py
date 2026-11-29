"""
The browser's session cookie: signed, so it holds across API restarts with nothing stored.

Its value is `<expiry>.<nonce>.<signature>`, the HMAC-SHA256 of `<expiry>.<nonce>` under a key derived from the
provider's secret (locally `fact dev`'s token). It is httpOnly, `SameSite=Strict`, and `Secure` unless the API is
reached on localhost. A write it authenticates must come with the API's own `Origin`.
"""

import hashlib
import hmac
import secrets
import time
from datetime import timedelta

from fastapi import Request, Response

COOKIE = "fact_session"
LIFETIME = timedelta(days=30)
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class SessionSigner:
    def __init__(self, secret: str) -> None:
        self._key = hmac.new(secret.encode(), b"fact session cookie", hashlib.sha256).digest()

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode(), hashlib.sha256).hexdigest()

    def issue(self, now: float | None = None) -> str:
        expiry = int((now or time.time()) + LIFETIME.total_seconds())
        payload = f"{expiry}.{secrets.token_urlsafe(16)}"
        return f"{payload}.{self._sign(payload)}"

    def valid(self, value: str, now: float | None = None) -> bool:
        payload, _, signature = value.rpartition(".")
        expiry, _, _ = payload.partition(".")
        if not expiry.isdigit() or not hmac.compare_digest(self._sign(payload), signature):
            return False
        return int(expiry) > (now or time.time())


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
