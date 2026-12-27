"""
The secrets a process holds, by name: what the scrub on write (`fact.core.secrets`) replaces as exact values.

`held_from_settings(settings)` reads them from the settings; `process_held()`: what this process holds, read once.
What a process is given while it runs (a runner's GitHub tokens, a step's harness secrets) it adds with `hold`, and
`given_held()` returns it: Sentry's scrubber reads both (`fact.core.error_reports`).
"""

from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import unquote, urlsplit

from fact.core.local_auth import read_local_token
from fact.core.settings import Settings, get_settings, pool_token


def _url_password(url: str) -> list[str]:
    try:
        password = urlsplit(url).password
    except ValueError:
        return []
    return [password, unquote(password)] if password else []


def _app_key(settings: Settings) -> str | None:
    if settings.github_app_private_key is not None:
        return settings.github_app_private_key.get_secret_value()
    if settings.github_app_private_key_path is None:
        return None
    try:
        return Path(settings.github_app_private_key_path).expanduser().read_text(encoding="utf-8")
    except OSError:
        return None  # no key to hold: nothing reads it either


def held_from_settings(settings: Settings) -> dict[str, str]:
    """
    Return every secret the settings hold, by name.

    Tokens, signing keys, the GitHub App key, database passwords, and `fact dev`'s local token. A runner adds what it
    gets for a run (its run token, the secrets its harness commands are given, the GitHub tokens) to this mapping.
    """
    named = {
        "service token": settings.service_token,
        "session secret": settings.session_secret,
        "Temporal JWT key": settings.temporal_jwt_key,
        "GitHub webhook secret": settings.github_webhook_secret,
        "Supabase secret key": settings.supabase.secret_key,
        "Resend API key": settings.email.resend_api_key,
        "S3 secret access key": settings.artifact_store.s3.secret_access_key if settings.artifact_store.s3 else None,
    }
    held = {name: secret.get_secret_value() for name, secret in named.items() if secret is not None}
    for entry in settings.runner.pools:  # each pool token the runner joins with
        if (token := pool_token(entry)) is not None:
            held[f"pool token of {entry.pool}"] = token.get_secret_value()
    held["GitHub App key"] = _app_key(settings) or ""
    held["local token"] = read_local_token(settings) or ""
    if settings.database_url is not None:
        for i, password in enumerate(_url_password(settings.database_url.get_secret_value())):
            held["database password" + (" (decoded)" if i else "")] = password
    return {name: value for name, value in held.items() if value}


_process_held: tuple[Settings, dict[str, str]] | None = None


def process_held(settings: Settings | None = None) -> dict[str, str]:
    """Return what this process holds (`held_from_settings`), read once per settings object."""
    global _process_held  # noqa: PLW0603 - one cache per process
    s = settings or get_settings()
    if _process_held is None or _process_held[0] is not s:
        _process_held = (s, held_from_settings(s))
    return dict(_process_held[1])


type Giver = Callable[[], Mapping[str, str]]

_givers: list[Giver] = []  # what the process was given while it runs, read at each call of `given_held`


def hold(giver: Giver) -> Callable[[], None]:
    """Add the secrets `giver` returns (read at each `given_held`) to what this process holds; return their removal."""
    _givers.append(giver)

    def release() -> None:
        if giver in _givers:
            _givers.remove(giver)

    return release


def given_held() -> dict[str, str]:
    """Return every secret this process was given while it runs (`hold`), by name."""
    held: dict[str, str] = {}
    for giver in _givers:
        held |= dict(giver())
    return held
