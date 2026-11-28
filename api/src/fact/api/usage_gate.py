"""
The scheduler's usage gate in the API process: calls the undocumented usage endpoint only when it must.

`UsageGate.check(now)` is called by `start_next` when it has a task to start and a free slot:

- gate off (`claude.usage_gate: false`, or ANTHROPIC_API_KEY set in the API's environment): no call;
- last answer had a full window and its `next_call_at` is ahead: no call, still full;
- else one call. A full window sets `next_call_at` to its reset plus `RESET_MARGIN`; a window still full once that
  has passed backs off `MIN_WAIT * stalls` (as the retired task loop's `wait_for_quota` did).

It reads the local Claude Code login: the API runs on the machine whose subscription the runs use. Given `sessions`,
the gate keeps its last answer and backoff in the database (`usage_gate`, one row): the API and each task sync pass
(a fresh process every pass) share them, so neither calls before the other's `next_call_at`, and an API restart keeps
them. `latest()` is what `GET /scheduler/preview` shows.
"""

import asyncio
import os
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta

from fact.core.claude_usage import ClaudeUsage, UsageUnavailableError, fetch_claude_usage, read_cli_token
from fact.core.models import UsageGateAnswer, utcnow
from fact.core.settings import ClaudeSettings
from fact.core.usage_gate import GateState, UsageCheck, full_reason, gate_windows
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

RESET_MARGIN = timedelta(seconds=90)
MIN_WAIT = timedelta(minutes=5)
API_KEY_VAR = "ANTHROPIC_API_KEY"  # pragma: allowlist secret
ROW_ID = 1


def read_usage() -> ClaudeUsage:
    """Read the local Claude Code login's usage (blocking)."""
    return fetch_claude_usage(read_cli_token())


class UsageGate:
    def __init__(
        self,
        claude: ClaudeSettings,
        fetch: Callable[[], ClaudeUsage] = read_usage,
        environ: Mapping[str, str] = os.environ,
        sessions: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._claude = claude
        self._sessions = sessions
        self._fetch = fetch
        self._environ = environ
        self._stalls = 0
        self.last: UsageCheck | None = None

    def _off_reason(self) -> str:
        if not self._claude.usage_gate:
            return "claude.usage_gate is false"
        if self._environ.get(API_KEY_VAR):
            return f"{API_KEY_VAR} is set: runs bill the API, not the subscription"
        return ""

    async def check(self, now: datetime) -> UsageCheck:
        if reason := self._off_reason():
            self.last = UsageCheck(state=GateState.OFF, reason=reason)
            return self.last
        await self._load()
        if self.last is not None and self.last.held(now):
            return self.last
        try:
            usage = await asyncio.to_thread(self._fetch)
        except UsageUnavailableError as exc:
            self.last = UsageCheck(state=GateState.UNAVAILABLE, error=str(exc), checked_at=now)
        else:
            self.last = self._answer(usage, now)
        await self._save()
        return self.last

    async def latest(self) -> UsageCheck | None:
        """Return the last answer of any process sharing the database (this one's without `sessions`); never calls."""
        await self._load()
        return self.last

    async def _load(self) -> None:
        if self._sessions is None:
            return
        async with self._sessions() as session:
            row = await session.get(UsageGateAnswer, ROW_ID)
        if row is not None:
            self.last, self._stalls = UsageCheck.model_validate(row.answer), row.stalls

    async def _save(self) -> None:
        if self._sessions is None or self.last is None:
            return
        answer = self.last.model_dump(mode="json")
        async with self._sessions() as session:
            await session.merge(UsageGateAnswer(id=ROW_ID, answer=answer, stalls=self._stalls, updated_at=utcnow()))
            await session.commit()

    def _answer(self, usage: ClaudeUsage, now: datetime) -> UsageCheck:
        windows = gate_windows(usage, self._claude)
        full = [w for w in windows if w.full]
        if not full:
            self._stalls = 0
            return UsageCheck(state=GateState.OK, windows=windows, checked_at=now)
        resume = max(w.resets_at for w in full) + RESET_MARGIN
        if resume > now:
            self._stalls = 0
        else:  # still full past its reset: back off, longer each time
            self._stalls += 1
            resume = now + MIN_WAIT * self._stalls
        return UsageCheck(
            state=GateState.FULL, windows=windows, reason=full_reason(windows), checked_at=now, next_call_at=resume
        )
