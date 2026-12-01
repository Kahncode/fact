"""
Which Claude account a token belongs to: the key its usage windows are stored under (`docs/spec/19-cloud.md`).

Usage limits belong to the account, so runners on one subscription share its rows and two subscriptions do not mix.
The usage response names no account; the OAuth profile does (`account.uuid`, stable for the account's life), and so
does the local Claude Code login's `.claude.json` (`oauthAccount.accountUuid`), read without a call. The key is
`claude-<account uuid>`.

A `claude setup-token` token carries only the inference scope: the profile and usage endpoints refuse it (403). Its
key is then `claude-t-<SHA-256 prefix of the token>`, the same on every machine holding that token, and nothing can
read its usage: its windows come from agent steps' streams only.
"""

import hashlib
import json
import os
import re
from pathlib import Path

from fact.core.claude_usage import UsageRefusedError, UsageUnavailableError, oauth_get

PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"
ACCOUNT_PREFIX = "claude-"
TOKEN_PREFIX = "claude-t-"  # noqa: S105 - a key prefix, not a secret
TOKEN_HASH_CHARS = 24
UUID_RE = re.compile(r"^[0-9a-f-]{8,43}$")  # fits the 50 characters of a usage account key with its prefix
SCOPE_REFUSED = frozenset({401, 403})


def account_key(account_uuid: str) -> str:
    """Return the usage key of a Claude account: `claude-<uuid>`."""
    uuid = account_uuid.strip().lower()
    if not UUID_RE.fullmatch(uuid):
        msg = "the Claude account id is not a UUID"
        raise UsageUnavailableError(msg)
    return ACCOUNT_PREFIX + uuid


def token_key(token: str) -> str:
    """Return the usage key of a token whose account cannot be read: the same on every machine holding it."""
    return TOKEN_PREFIX + hashlib.sha256(token.encode()).hexdigest()[:TOKEN_HASH_CHARS]


def fetch_account_uuid(token: str, *, timeout: float = 15) -> str:
    """Return the account the token belongs to, from the OAuth profile (blocking); raise when it refuses."""
    payload = oauth_get(PROFILE_URL, token, timeout=timeout)
    account = payload.get("account") if isinstance(payload, dict) else None
    uuid = account.get("uuid") if isinstance(account, dict) else None
    if not isinstance(uuid, str):
        msg = "the OAuth profile names no account"
        raise UsageUnavailableError(msg)
    return uuid


def cli_account_uuid(config_dir: Path | None = None) -> str | None:
    """Return the account of the local Claude Code login, from its `.claude.json`; None when it has none."""
    explicit = config_dir or (Path(d) if (d := os.environ.get("CLAUDE_CONFIG_DIR")) else None)
    path = explicit / ".claude.json" if explicit else Path.home() / ".claude.json"
    try:
        uuid = json.loads(path.read_text(encoding="utf-8"))["oauthAccount"]["accountUuid"]
    except OSError, KeyError, TypeError, ValueError:
        return None
    return uuid if isinstance(uuid, str) and uuid else None


def token_account(token: str) -> tuple[str, bool]:
    """
    Return the usage key of an explicit token and whether it can read the usage endpoint (blocking).

    A token the profile refuses for its scope keys by its hash and cannot read; any other failure raises
    `UsageUnavailableError`, to be tried again (a key that changes would split the account's rows).
    """
    try:
        return account_key(fetch_account_uuid(token)), True
    except UsageRefusedError as exc:
        if exc.status in SCOPE_REFUSED:
            return token_key(token), False
        raise
