"""
The local auth provider's token: `<data_dir>/local-token`, a random secret `fact dev` generates once.

Local processes (the workers, the task sync, the CLI) send it as a Bearer token on every call to the API, which accepts
it as a `service` credential in `local`, `test` and `dev` only (`fact.api.auth`). It stays until `fact reset` wipes
`data_dir`. Never log or print it.
"""

import contextlib
import os
import secrets
from pathlib import Path

from fact.core.settings import Settings

TOKEN_FILE = "local-token"  # noqa: S105 (its file name)
TOKEN_BYTES = 32


def token_path(settings: Settings) -> Path:
    return settings.data_dir / TOKEN_FILE


def read_local_token(settings: Settings) -> str | None:
    """Return the token, or None when nothing generated it yet."""
    try:
        token = token_path(settings).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return token or None


def ensure_local_token(settings: Settings) -> str:
    """Return the token, generating it first if there is none (readable by its owner only)."""
    path = token_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(secrets.token_urlsafe(TOKEN_BYTES))
    token = read_local_token(settings)
    if token is None:
        msg = f"{path} is empty: delete it and start `fact dev` again"
        raise RuntimeError(msg)
    return token


def auth_headers(settings: Settings) -> dict[str, str]:
    """
    Return the `Authorization` header a client of the API sends, or none when there is no token.

    `settings.service_token` when set (hosted: the control worker, the task sync), else the local token.
    """
    secret = settings.service_token
    token = secret.get_secret_value() if secret is not None else read_local_token(settings)
    return {"Authorization": f"Bearer {token}"} if token else {}
