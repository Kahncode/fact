"""
The `webhook` class's credential: GitHub signs each delivery's body with the App's webhook secret (HMAC SHA-256).

A delivery is accepted only while webhooks are on (`github_webhooks`) with a secret (`github_webhook_secret`), and only
with `X-Hub-Signature-256: sha256=<hex>` matching its body; anything else is refused like a missing credential (401).
"""

import hashlib
import hmac

from fact.core.settings import Settings
from fastapi import Request

SIGNATURE = "x-hub-signature-256"
PREFIX = "sha256="


def signature(secret: str, body: bytes) -> str:
    """Return the `X-Hub-Signature-256` value GitHub sends with `body`."""
    return PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def signed(settings: Settings, request: Request) -> bool:
    """Whether the request is a delivery signed with the App's webhook secret, webhooks being on."""
    secret = settings.github_webhook_secret
    sent = request.headers.get(SIGNATURE)
    if not settings.github_webhooks or secret is None or not secret.get_secret_value() or sent is None:
        return False
    expected = signature(secret.get_secret_value(), await request.body())
    return hmac.compare_digest(expected.encode(), sent.strip().encode())
