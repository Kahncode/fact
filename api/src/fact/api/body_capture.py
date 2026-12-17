"""Capture small JSON bodies for the request log, with secrets masked."""

import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode

from starlette.datastructures import Headers

MAX_LOGGED_BODY_BYTES = 8 * 1024
# Searched in the lowercase name without separators: `access_token`, `accessToken` and `X-Access-Token` all match
_SECRET_PARTS = (
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "email",  # not a secret, but an address is personal data no log keeps (an invitation's, say)
    "jwt",
    "passphrase",
    "passwd",
    "password",
    "privatekey",
    "pwd",
    "secret",
    "signature",
    "token",
)
_MASK = "***"


def is_secret_key(key: str) -> bool:
    """Tell whether a JSON key, header name or query parameter looks like it holds a secret (`accessToken`, ...)."""
    compact = re.sub(r"[^a-z0-9]", "", key.lower())
    return any(part in compact for part in _SECRET_PARTS)


def mask_headers(headers: Headers) -> dict[str, str]:
    return {k: _MASK if is_secret_key(k) else v for k, v in headers.items()}


def mask_query(query_string: bytes) -> str:
    """Return the query string with the value of every secret-looking parameter masked."""
    pairs = parse_qsl(query_string.decode("latin-1"), keep_blank_values=True)
    return urlencode([(k, _MASK if is_secret_key(k) else v) for k, v in pairs], safe="*")


def is_json(headers: Headers) -> bool:
    return headers.get("content-type", "").split(";")[0].strip().lower() == "application/json"


def _mask_all_but_numbers(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, dict):
        return {k: _mask_all_but_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_all_but_numbers(v) for v in value]
    return value if value is None or isinstance(value, int | float) else _MASK


def _mask_item(key: str, value: Any) -> Any:  # noqa: ANN401
    if not is_secret_key(key):
        return mask_secrets(value)
    # `tokens` names counts (`input_tokens: 5`, `tokens: {"input": 5}`) as well as secrets: numbers stay readable
    return _mask_all_but_numbers(value) if "tokens" in key.lower() else _MASK


def _holds_rejected_secret(error: dict[str, Any]) -> bool:
    """
    Tell whether a validation error (a 422's `detail` item) may repeat a secret in its `input` and `ctx`.

    It does when its `loc` names a secret (`["body", "password"]`), or when the whole body was refused as text
    (`["body"]`, sent as a JSON string or without its content type): no key says what that text holds.
    """
    loc = error.get("loc")
    if not isinstance(loc, list):
        return False
    return any(is_secret_key(str(part)) for part in loc) or (loc == ["body"] and isinstance(error.get("input"), str))


def mask_secrets(value: Any) -> Any:  # noqa: ANN401
    """Return a copy of parsed JSON with every secret-looking value, a validation error's included, as `***`."""
    if isinstance(value, list):
        return [mask_secrets(v) for v in value]
    if not isinstance(value, dict):
        return value
    masked = {k: _mask_item(str(k), v) for k, v in value.items()}
    if _holds_rejected_secret(value):
        masked |= {k: _MASK for k in ("input", "ctx") if k in value}
    return masked


class BodyCapture:
    """Collects body chunks up to a limit; `value()` is the masked JSON, or None if empty, too big or not JSON."""

    def __init__(self, headers: Headers, limit: int = MAX_LOGGED_BODY_BYTES) -> None:
        declared = headers.get("content-length")
        self.enabled = is_json(headers) and not (declared and declared.isdigit() and int(declared) > limit)
        self.limit = limit
        self.size = 0
        self.chunks: list[bytes] = []

    def add(self, chunk: bytes) -> None:
        if not self.enabled:
            return
        self.size += len(chunk)
        if self.size > self.limit:
            self.enabled = False
            self.chunks.clear()
        else:
            self.chunks.append(chunk)

    def value(self) -> Any:  # noqa: ANN401
        if not self.enabled or not self.chunks:
            return None
        try:
            body = json.loads(b"".join(self.chunks))
            return _MASK if isinstance(body, str) else mask_secrets(body)  # a bare string: no key says what it holds
        except ValueError, RecursionError:  # deeply nested JSON must never break logging
            return None
