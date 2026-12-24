"""
Codex's login on a ChatGPT plan: the one `auth.json` of the machine a session links to, and what its failures ask for.

The runner names the file in `FACT_HARNESS_LOGIN`. The session's Codex home gets a symlink to it, never a copy: a refresh
rotates the refresh token, so every other copy would fail at its next one. Codex follows the link, writes each refresh
into that file and takes its lock beside it, which is how sessions running at once share it; fact refreshes nothing.

What Codex says of a refresh that failed (codex-cli 0.180.0, each seen against a stand-in for OpenAI's token endpoint):

| Codex's message | `failure_of` | What follows (`fact.harness.codex.adapter`) |
| --- | --- | --- |
| `Failed to refresh token: 500 ...`, `error sending request for url (.../oauth/token)` | `unreachable` | tried again after each of `BACKOFF_S` |
| `... your refresh token was already used`, `... you have since logged out or signed in to another account` | `replaced` | tried again once the file has changed, waited for at most `CHANGE_WAIT_S` |
| any other `Your access token could not be refreshed ...`: it expired, was revoked, or `invalid_grant` | `refused` | `credential_error`: a person signs in again |
"""

import asyncio
import hashlib
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Literal

from fact.core.harness_spec import LOGIN_ENV
from fact.harness.codex.errors import CredentialError
from fact.harness.codex.usage_windows import AUTH_FILE

BACKOFF_S = (5.0, 15.0, 45.0, 120.0)  # between tries of a refresh OpenAI did not answer; Codex already retried each
CHANGE_WAIT_S = 120.0  # how long the winner of a race of two refreshes may take to write its tokens
CHANGE_POLL_S = 1.0
MAX_REPLACED = 3  # tries after a login replaced under the session
SLEEP: Callable[[float], Awaitable[None]] = asyncio.sleep  # tests put a stand-in here
SIGN_IN_AGAIN = "sign Codex in again with `fact runner configure` on the machine"

type LoginFailure = Literal["replaced", "refused", "unreachable"]

_REPLACED = re.compile(
    r"refresh token was already used|refresh_token_reused|since logged out or signed in", re.IGNORECASE
)
_REFUSED = re.compile(
    r"access token could not be refreshed|refresh_token_(expired|invalidated)|invalid_grant", re.IGNORECASE
)
_UNREACHABLE = re.compile(r"failed to refresh token|error sending request for url \([^)]*/oauth/token", re.IGNORECASE)


def failure_of(message: str) -> LoginFailure | None:
    """Return what a refresh of the login that stopped the session asks for; None: something else stopped it."""
    if _REPLACED.search(message):
        return "replaced"
    if _REFUSED.search(message):
        return "refused"
    return "unreachable" if _UNREACHABLE.search(message) else None


def link_login(home: Path, environ: Mapping[str, str] | None = None) -> Path | None:
    """
    Link the session's `auth.json` in `home` to the machine's login; return that file, None when no login signs it in.

    `CredentialError` when it cannot be read or linked. A link an earlier session of the workspace left goes when this
    one signs in with a key.
    """
    named = (os.environ if environ is None else environ).get(LOGIN_ENV)
    link = home / AUTH_FILE
    if not named:
        if link.is_symlink():
            link.unlink()
        return None
    login = Path(named)
    if not os.access(login, os.R_OK):
        msg = (
            f"the login {login} cannot be read here: it is gone, was made after this workspace, or belongs to another"
            f" user (a pool in Docker refreshed it: give this pool a login of its own); {SIGN_IN_AGAIN}"
        )
        raise CredentialError(msg)
    if link.is_symlink() and link.resolve() == login.resolve():
        return login
    try:
        home.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(login)
    except OSError as exc:
        msg = f"cannot link {link} to the login {login}: {exc} (on Windows, turn Developer Mode on to allow symlinks)"
        raise CredentialError(msg) from exc
    return login


def _mark(login: Path) -> str:
    try:
        return hashlib.sha256(login.read_bytes()).hexdigest()
    except OSError:
        return ""


class LoginRetries:
    """Whether a session its login stopped is tried again, after waiting for what it needs; one per session."""

    def __init__(self, login: Path | None) -> None:
        self._login = login
        self._mark = ""
        self._unreachable = self._replaced = 0

    def starting(self) -> None:
        """Keep what the login file holds as `codex` starts: a refresh of another session changes it."""
        self._mark = _mark(self._login) if self._login is not None else ""

    async def again(self, failure: LoginFailure | None) -> bool:
        """Wait for what `failure` needs, then return whether to try the session again."""
        if self._login is None:
            return False
        if failure == "unreachable" and self._unreachable < len(BACKOFF_S):
            await SLEEP(BACKOFF_S[self._unreachable])
            self._unreachable += 1
            return True
        if failure == "replaced" and self._replaced < MAX_REPLACED:
            self._replaced += 1
            return await self._changed()
        return False

    async def _changed(self) -> bool:
        for _ in range(int(CHANGE_WAIT_S / CHANGE_POLL_S)):
            if self._login is not None and _mark(self._login) != self._mark:
                return True
            await SLEEP(CHANGE_POLL_S)
        return False
