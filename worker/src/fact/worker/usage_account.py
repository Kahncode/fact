"""
A runner's harness account: which Claude account it is, its stored usage windows, and until when its reserve pauses.

The factory database holds the account's windows (`docs/spec/19-cloud.md`, Usage limits belong to the harness
account): `Account.store` takes them as the API returned them, each round, and `paused_until` is computed from them
alone, so every runner of the account pauses and resumes together. Windows an agent step's stream reported are
`observe`d until the next stored copy, which includes them once written. The account's key is the Claude account the
token belongs to (`fact.core.claude_account`), found once (`resolve`); a token that cannot read its usage (a
`claude setup-token` token: no profile scope) never claims the read.
"""

import asyncio
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fact.core.claude_account import account_key, cli_account_uuid, fetch_account_uuid, token_account
from fact.core.claude_usage import (
    ClaudeUsage,
    UsageRefusedError,
    UsageUnavailableError,
    UsageWindow,
    fetch_claude_usage,
    read_cli_token,
)
from fact.core.logging import get_logger
from fact.core.settings import ClaudeSettings, Settings
from fact.core.usage_reserve import paused_until

log = get_logger(__name__)

API_KEY_VAR = "ANTHROPIC_API_KEY"  # pragma: allowlist secret
IDENTIFY_RETRY = timedelta(minutes=5)  # how long after a failed lookup of the account the runner tries again


@dataclass(frozen=True)
class ClaudeLogin:
    """The Claude credential a runner reads usage with: the `.env` token, else (None) the machine's Claude Code login."""

    token: str | None = None

    def identify(self) -> tuple[str, bool]:
        """Return the account's usage key and whether this login can read its usage (blocking)."""
        if self.token is not None:
            return token_account(self.token)
        uuid = cli_account_uuid() or fetch_account_uuid(read_cli_token())
        return account_key(uuid), True

    def read(self) -> ClaudeUsage:
        """Read the account's windows from the usage endpoint (blocking)."""
        return fetch_claude_usage(self.token or read_cli_token())


def claude_login(settings: Settings, environ: Mapping[str, str] = os.environ) -> ClaudeLogin | None:
    """Return the runner's Claude login; None when the harness bills the API key instead (no windows)."""
    if environ.get(API_KEY_VAR):
        return None
    token = settings.claude_code_oauth_token
    return ClaudeLogin(token.get_secret_value() if token else None)


def stored_usage(rows: list[dict[str, Any]]) -> ClaudeUsage:
    """Return the windows as `PUT /usage/{account}` and `GET /runner/usage/{account}` return them."""
    return ClaudeUsage(
        windows=tuple(
            UsageWindow(
                name=r["window"],
                utilization=r["utilization"],
                resets_at=datetime.fromisoformat(r["resets_at"]),
                rejected=bool(r.get("rejected")),
            )
            for r in rows
        )
    )


def read_outcome(exc: UsageUnavailableError | None) -> dict[str, Any]:
    """Return the outcome of a read as `PUT /usage/{account}` takes it (`read`)."""
    if exc is None:
        return {"result": "ok"}
    if isinstance(exc, UsageRefusedError):
        return {"result": "refused", "status": exc.status, "retry_after": exc.retry_after, "error": str(exc)[:2000]}
    return {"result": "failed", "error": str(exc)[:2000]}


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class Account:
    """The runner's harness account: its key, the windows the factory stored, and until when its reserve pauses."""

    def __init__(
        self, claude: ClaudeSettings, login: ClaudeLogin | None, *, may_claim: Callable[[], bool] = lambda: True
    ) -> None:
        self._claude, self._login = claude, login
        self.may_claim = may_claim  # False on a draining generation's runner: the newest one claims
        self.name: str | None = None
        self.can_read = False
        self.usage = ClaudeUsage()
        self._identify_after: datetime | None = None

    async def resolve(self, now: datetime) -> str | None:
        """Return the account's key, looked up once; None without a login or while it cannot be found."""
        if self.name is not None or self._login is None:
            return self.name
        if self._identify_after is not None and now < self._identify_after:
            return None
        try:
            self.name, self.can_read = await asyncio.to_thread(self._login.identify)
        except UsageUnavailableError as exc:
            self._identify_after = now + IDENTIFY_RETRY
            log.warning("account_unidentified", error=str(exc))
            return None
        if not self.can_read:
            log.warning("account_usage_unreadable", account=self.name, why="the token lacks the user:profile scope")
        log.info("usage_account", account=self.name, can_read=self.can_read)
        return self.name

    def observe(self, usage: ClaudeUsage) -> None:
        """Take windows an agent step's stream reported, until the next stored copy (which then holds them)."""
        self.usage = self.usage.merge(usage)

    def store(self, rows: list[dict[str, Any]]) -> None:
        """Take the account's windows as the factory stored them."""
        self.usage = stored_usage(rows)

    def wants_read(self, state: dict[str, Any], now: datetime) -> bool:
        """Whether to claim the read: this login can read, it may claim, and the stored state says it is due."""
        if not (self.can_read and self.may_claim()):
            return False
        moments = (_moment(state.get("next_read_at")), _moment(state.get("read_claimed_until")))
        return all(m is None or m <= now for m in moments)

    async def read(self) -> tuple[ClaudeUsage, dict[str, Any]]:
        """Read the endpoint (once the factory granted the read); return the windows and the read's outcome."""
        if self._login is None:
            return ClaudeUsage(), read_outcome(UsageUnavailableError("no Claude login"))
        try:
            return await asyncio.to_thread(self._login.read), read_outcome(None)
        except UsageUnavailableError as exc:
            log.warning("account_usage_unavailable", account=self.name, error=str(exc))
            return ClaudeUsage(), read_outcome(exc)

    def paused_until(self, now: datetime) -> datetime | None:
        return paused_until(self.usage, self._claude, now)

    def pauser(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> Callable[[], bool]:
        """Return whether the runner is paused now: what its `Slots` ask before polling (`fact.worker.slots`)."""
        return lambda: self.paused_until(clock()) is not None
