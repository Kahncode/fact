"""
The scrubber: a best-effort safety net over the logs and transcripts an anonymous visitor reads (`19-cloud.md`, Auth).

Agents echo whatever they read or run, so a secret may reach a log. Each line (or a whole text) is scrubbed on read,
storage keeps the truth, in two layers: the exact values of the API's own secrets, and a short curated list of
vendor-prefixed patterns. No entropy detection: a commit SHA, a UUID or a hex hash is left as written. It is not a
guarantee: a secret that is neither one of ours nor shaped like a known vendor's token goes through.
"""

import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import unquote, urlsplit

from fact.core.settings import Settings

MARKER = "[scrubbed]"
MIN_SECRET_LENGTH = 8  # a shorter exact value is never used: it would mangle ordinary text

_PEM_BEGIN = r"-----BEGIN (?P<label>[A-Z0-9 ]*)PRIVATE KEY-----"
# A whole private key block; without its END line (a cut log) everything after BEGIN goes
_PEM_BLOCK = re.compile(_PEM_BEGIN + r".*?(?:-----END (?P=label)PRIVATE KEY-----|\Z)", re.DOTALL)
# Within one line: from BEGIN to END when both are on it (a JSON transcript line with `\n` escapes), else to its end
_PEM_IN_LINE = re.compile(_PEM_BEGIN + r".*?(?:-----END (?P=label)PRIVATE KEY-----|$)")

_PATTERNS = (
    # GitHub: classic, OAuth, user-to-server, server-to-server and refresh tokens, then fine-grained ones
    re.compile(r"\bgh[opsur]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),  # Anthropic API keys and Claude Code OAuth tokens
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),  # AWS access key ids
    re.compile(r"\bxox[bp]-[A-Za-z0-9-]{10,}"),  # Slack bot and user tokens
)
# The value of an `Authorization: Bearer ...` header, also as a JSON or Python mapping entry; the name stays
_BEARER = re.compile(r"""(authorization["']?\s*[:=]\s*["']?bearer\s+)[^\s"',;]+""", re.IGNORECASE)


def _exact_values(secrets: Iterable[str]) -> list[str]:
    """Every value long enough to scrub, longest first; a multi-line secret (a PEM) also gives each of its lines."""
    values: set[str] = set()
    for secret in secrets:
        values.add(secret)
        if "\n" in secret:
            values.update(line.strip() for line in secret.splitlines() if not line.strip().startswith("-----"))
    return sorted((v for v in values if len(v) >= MIN_SECRET_LENGTH), key=lambda v: (-len(v), v))


class Scrubber:
    """Replace the given secrets' exact values and known token shapes with `MARKER`."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        values = _exact_values(secrets)
        self._exact = re.compile("|".join(map(re.escape, values))) if values else None

    def _scrub(self, s: str, pem: re.Pattern[str]) -> str:
        if self._exact is not None:
            s = self._exact.sub(MARKER, s)
        s = pem.sub(MARKER, s)
        for pattern in _PATTERNS:
            s = pattern.sub(MARKER, s)
        return _BEARER.sub(lambda m: m.group(1) + MARKER, s)

    def scrub_line(self, line: str) -> str:
        """Scrub one line; a private key block is caught only as far as it is on this line."""
        return self._scrub(line, _PEM_IN_LINE)

    def scrub_text(self, text: str) -> str:
        """Scrub a whole text, a private key block across all its lines."""
        return self._scrub(text, _PEM_BLOCK)

    def scrub_data(self, value: Any) -> Any:  # noqa: ANN401 - any JSON value
        """Return JSON data with every string in it scrubbed as a line."""
        if isinstance(value, str):
            return self.scrub_line(value)
        if isinstance(value, dict):
            return {k: self.scrub_data(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.scrub_data(v) for v in value]
        return value


def _url_password(url: str) -> list[str]:
    try:
        password = urlsplit(url).password
    except ValueError:
        return []
    return [password, unquote(password)] if password else []


def secrets_from_settings(settings: Settings) -> list[str]:
    """Every secret value the settings hold: tokens, signing keys, the GitHub App key, database passwords."""
    held = [
        settings.service_token,
        settings.pool_token,
        settings.session_secret,
        settings.temporal_jwt_key,
        settings.github_app_private_key,
        settings.github_webhook_secret,
        settings.artifact_store.s3.secret_access_key if settings.artifact_store.s3 else None,
    ]
    values = [s.get_secret_value() for s in held if s is not None]
    if settings.database_url is not None:
        values += _url_password(settings.database_url.get_secret_value())
    return [v for v in values if v]
