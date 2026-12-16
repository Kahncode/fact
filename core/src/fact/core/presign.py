"""
Presigned artifact URLs of the local store: what an S3 presigned URL is, served by the API (`docs/spec/hosting.md`).

A URL names the method, the key and an expiry, signed with HMAC-SHA256 under a key derived from the API's secret
(locally `fact dev`'s token): `/api/v1/presigned/<key>?expires=<unix>&signature=<hex>`. Whoever holds it may do that
one method on that one key until it expires, with no other credential, as with a presigned URL of Supabase Storage.
"""

import hashlib
import hmac
import time
from urllib.parse import quote, urlencode

PRESIGNED_PATH = "/api/v1/presigned"


class URLSigner:
    def __init__(self, secret: str) -> None:
        self._key = hmac.new(secret.encode(), b"fact presigned artifact url", hashlib.sha256).digest()

    def _sign(self, method: str, key: str, expires: int) -> str:
        return hmac.new(self._key, f"{method.upper()}\n{key}\n{expires}".encode(), hashlib.sha256).hexdigest()

    def url(self, method: str, key: str, expires_in: int, now: float | None = None) -> str:
        """Return the path (no host) that allows `method` on `key` for `expires_in` seconds."""
        expires = int((now or time.time()) + expires_in)
        query = urlencode({"expires": expires, "signature": self._sign(method, key, expires)})
        return f"{PRESIGNED_PATH}/{quote(key)}?{query}"

    def valid(
        self, method: str, key: str, expires: str | None, signature: str | None, now: float | None = None
    ) -> bool:
        """Whether `signature` allows `method` on `key`, and `expires` has not passed."""
        if expires is None or signature is None or not expires.isdigit():
            return False
        if not hmac.compare_digest(self._sign(method, key, int(expires)).encode(), signature.encode()):
            return False
        return int(expires) > (now or time.time())
