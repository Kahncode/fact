"""
Web Push: the key pair that signs what is sent, its encryption for one browser, and the push service's answer.

The key pair (VAPID, RFC 8292) is derived from the secret that signs the sessions, under a label of its own: nothing
stores it, and only its public half leaves this module. A message is encrypted for its browser (RFC 8291, `aes128gcm`),
so the push service reads none of it. `Topic`, the group's, makes a newer message replace the one of its group that a
sleeping device has not received.
"""

import base64
import hashlib
import hmac
import os
import time
from dataclasses import dataclass, field
from enum import StrEnum
from http import HTTPStatus
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fact.api.push.decision import Message
from fact.core.logging import get_logger

log = get_logger(__name__)

KEY_LABEL = b"fact web push key pair"
P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
CONTACT = "https://sofact.dev"  # who a push service may write to about these messages
SIGNED_FOR_S = 12 * 3600  # RFC 8292 allows a day at most
KEPT_FOR_S = 24 * 3600  # how long a push service keeps a message for a device that is off
TIMEOUT_S = 10.0
RECORD_SIZE = 4096
P256_POINT_BYTES = 65  # an uncompressed point: 0x04, x, y
AUTH_BYTES = 16
# The push services of the browsers there are: the API calls no other address a person gives it
PUSH_SERVICES = (
    "googleapis.com",  # Chrome, Edge on Android, Brave, Opera
    "push.services.mozilla.com",  # Firefox
    "push.apple.com",  # Safari, and every browser on an iPhone
    "notify.windows.com",  # Edge
)


class Sent(StrEnum):
    """What became of a send."""

    ACCEPTED = "accepted"
    GONE = "gone"  # the browser is no longer subscribed: its device is deleted
    REFUSED = "refused"  # sending it again changes nothing, such as after the key pair changed
    FAILED = "failed"  # the push service is out of reach or busy: sent again later


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def private_key_of(secret: str) -> ec.EllipticCurvePrivateKey:
    """Derive the key pair from the session secret: the same one at every start."""
    seed = hmac.new(secret.encode(), KEY_LABEL, hashlib.sha512).digest()
    return ec.derive_private_key(int.from_bytes(seed) % (P256_ORDER - 1) + 1, ec.SECP256R1())


def refused_subscription(endpoint: str, p256dh: str, auth_secret: str) -> str | None:
    """Say why a browser's subscription cannot be sent to, None when it can."""
    try:
        url = urlsplit(endpoint)
        host, port = url.hostname or "", url.port
    except ValueError:
        return "the endpoint is not a URL"
    known = any(host == service or host.endswith(f".{service}") for service in PUSH_SERVICES)
    if url.scheme != "https" or port is not None or url.username is not None or not known:
        return "the endpoint is not a browser's push service"
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64url(p256dh))
        sized = len(unb64url(p256dh)) == P256_POINT_BYTES and len(unb64url(auth_secret)) == AUTH_BYTES
    except ValueError:
        sized = False
    return None if sized else "the keys are not a browser's push subscription's"


def encrypt(
    message: bytes,
    p256dh: str,
    auth_secret: str,
    *,
    salt: bytes | None = None,
    sender: ec.EllipticCurvePrivateKey | None = None,
) -> bytes:
    """Encrypt `message` for one browser (RFC 8291); `salt` and `sender` are new for each message but in a test."""
    salt = salt or os.urandom(16)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    theirs, ours = unb64url(p256dh), _point(sender.public_key())
    shared = sender.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    secret = _hkdf(shared, unb64url(auth_secret), b"WebPush: info\x00" + theirs + ours, 32)
    key = _hkdf(secret, salt, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(secret, salt, b"Content-Encoding: nonce\x00", 12)
    header = salt + RECORD_SIZE.to_bytes(4) + bytes([len(ours)]) + ours
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)  # 0x02 ends the last record


def _hkdf(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


@dataclass
class WebPush:
    """Sends to browsers; `transport` is a test's push service."""

    _key: ec.EllipticCurvePrivateKey = field(repr=False)
    transport: httpx.AsyncBaseTransport | None = None

    @classmethod
    def of_secret(cls, secret: str | None) -> WebPush | None:
        """Return the sender of the factory whose sessions `secret` signs; None without one."""
        return None if secret is None else cls(private_key_of(secret))

    @property
    def public_key(self) -> str:
        """The key a browser subscribes with (`applicationServerKey`)."""
        return b64url(_point(self._key.public_key()))

    def _authorization(self, endpoint: str) -> str:
        url = urlsplit(endpoint)
        claims = {"aud": f"{url.scheme}://{url.netloc}", "exp": int(time.time()) + SIGNED_FOR_S, "sub": CONTACT}
        return f"vapid t={jwt.encode(claims, self._key, algorithm='ES256')}, k={self.public_key}"

    async def send(self, endpoint: str, p256dh: str, auth_secret: str, message: Message) -> Sent:
        """Send one message; a failure is logged and returned, never raised."""
        host = urlsplit(endpoint).hostname
        headers = {
            "Authorization": self._authorization(endpoint),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(KEPT_FOR_S),
            "Topic": f"fact-{message.group}",
            "Urgency": "high" if message.alert else "normal",
        }
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=TIMEOUT_S) as client:
                body = encrypt(message.body, p256dh, auth_secret)
                response = await client.post(endpoint, content=body, headers=headers)
        except httpx.HTTPError as exc:
            log.warning("push_failed", service=host, error=type(exc).__name__)
            return Sent.FAILED
        if response.is_success:
            return Sent.ACCEPTED
        if response.status_code in {HTTPStatus.NOT_FOUND, HTTPStatus.GONE}:
            return Sent.GONE
        log.warning("push_refused", service=host, status=response.status_code)
        busy = response.is_server_error or response.status_code == HTTPStatus.TOO_MANY_REQUESTS
        return Sent.FAILED if busy else Sent.REFUSED
