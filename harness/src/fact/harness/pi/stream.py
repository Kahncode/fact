"""
Pi's JSON event stream (`pi --mode json`), read into fact's events and the session's result.

Each line is one Pi event. The session header (`type: session`) gives the session id; an assistant `message_end`
gives the agent's text and that model call's usage (tokens, cache reads and writes, cost in USD, as Pi reports them);
`tool_execution_start` and `tool_execution_end` give the tool calls and their results; each `turn_end` is a turn; the
model each assistant message names is the one that served it (the last one kept). The
answer is the `details` of the last `submit_answer` call that did not fail (`fact.harness.pi.extension`).

Pi retries a transient provider error itself (`auto_retry_start`); one it gives up on ends the session with an
assistant message whose `stopReason` is `error` and whose `errorMessage` says why, and a key it cannot find stops it
before the session starts, on stderr. That text decides `credential_error` (an invalid or missing key) and
`rate_limited` (a usage or rate limit, its reset read from the text when it gives one).

A retry (`auto_retry_start`) and a compaction (`compaction_start`) are each a progress line and a notice; an event type
not read here (`EVENT_TYPES`) is an `unknown` notice, once per type (`fact.harness.notices`).
"""

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from fact.core.claude_usage import MILLIS_THRESHOLD
from fact.core.harness_protocol import (
    MessageEvent,
    NoticeEvent,
    ProgressEvent,
    SessionEnd,
    SessionEvent,
    ToolCallEvent,
    ToolResultEvent,
    UsageEvent,
)
from fact.core.model_columns import as_utc
from fact.core.types import Usage
from fact.harness.notices import UnknownTypes
from fact.harness.pi.extension import SUBMIT_TOOL
from pydantic import BaseModel

# A refused or missing credential, in the provider's words or Pi's ("No API key found for openrouter")
CREDENTIAL_RE = re.compile(
    r"no api key|api key not valid|invalid[ _-]?(?:x-)?api[ _-]?key|incorrect api key|invalid[ _-]?(?:auth|bearer)"
    r"|authentication[ _]?(?:error|failed)|unauthorized|unauthenticated|(?<![a-z0-9])401(?![a-z0-9])",
    re.IGNORECASE,
)
# A usage or rate limit that outlasted Pi's own retries, quota and credit exhaustion included
LIMIT_RE = re.compile(
    r"usage[ _]?limit|rate[ _-]?limit|too many requests|limit reached|limit exceeded|quota|out of budget"
    r"|insufficient[ _](?:credits|balance)|resource[ _]?exhausted|(?<![a-z0-9])(?:402|429)(?![a-z0-9])",
    re.IGNORECASE,
)
# The event types read here or knowingly passed over: the agent's and turns' bounds, partial messages and tool updates,
# a retry's or compaction's end (its start says it), the steering queue
EVENT_TYPES = frozenset(
    {"session", "agent_start", "agent_end", "agent_settled", "turn_start", "turn_end", "queue_update"}
    | {"message_start", "message_update", "message_end"}
    | {"tool_execution_start", "tool_execution_update", "tool_execution_end"}
    | {"auto_retry_start", "auto_retry_end", "compaction_start", "compaction_end"}
)
_ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")
_EPOCH_RE = re.compile(r"\"?(?:resets?_?at|reset_time)\"?\s*[:=]\s*(\d{9,13})", re.IGNORECASE)
_RELATIVE_RE = re.compile(
    r"(?:try again|retry|resets?)\s+(?:in|after)\s+((?:\d+(?:\.\d+)?\s*(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)"
    r"(?![a-z])[\s,and]*)+)",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(h|m|s)", re.IGNORECASE)
_SECONDS = {"h": 3600, "m": 60, "s": 1}


def limit_resets_at(text: str, now: datetime) -> datetime | None:
    """Return when a usage limit resets, from its error text: a timestamp, an epoch `resets_at`, or `in 2h 5m`."""
    if (match := _EPOCH_RE.search(text)) is not None:
        epoch = int(match.group(1))
        return datetime.fromtimestamp(epoch / 1000 if epoch > MILLIS_THRESHOLD else epoch, UTC)
    if (match := _ISO_RE.search(text)) is not None:
        try:
            at = datetime.fromisoformat(match.group(0).replace(" ", "T"))
        except ValueError:
            at = None
        if at is not None:
            return as_utc(at)
    if (match := _RELATIVE_RE.search(text)) is not None:
        seconds = sum(float(n) * _SECONDS[unit[0].lower()] for n, unit in _DURATION_RE.findall(match.group(1)))
        return now + timedelta(seconds=seconds)
    return None


def error_end(text: str) -> SessionEnd:
    """How an error ends the session: `credential_error`, `rate_limited`, else `error`."""
    if CREDENTIAL_RE.search(text):
        return "credential_error"
    if LIMIT_RE.search(text):
        return "rate_limited"
    return "error"


def _retry_notice(event: dict[str, Any]) -> NoticeEvent:
    """Return the notice of a model call Pi tries again: rate limited or failed, when and which attempt."""
    error = str(event.get("errorMessage") or "")
    text = "Rate limited" if LIMIT_RE.search(error) else "API request failed"
    if isinstance(delay := event.get("delayMs"), int | float):
        text += f" · retrying in {max(1, round(delay / 1000))} s"
    attempt, most = event.get("attempt"), event.get("maxAttempts")
    if isinstance(attempt, int) and isinstance(most, int):
        text += f" (attempt {attempt} of {most})"
    return NoticeEvent(notice_type="api_retry", severity="warning", text=f"{text}: {error}" if error else text)


def parse_line(line: str) -> dict[str, Any] | None:
    """One stream line as a dict, or None for blank or non-JSON lines."""
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def _text(content: Any) -> str:  # noqa: ANN401 - a string or a list of content blocks
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return "\n".join(p for p in parts if isinstance(p, str))
    return ""


def _int(usage: dict[str, Any], key: str) -> int:
    value = usage.get(key)
    return int(value) if isinstance(value, int | float) else 0


class Stream:
    """
    What a session's events said, kept across every Pi process of the session (the corrective turn's too).

    `events(event)` adds an event and returns fact's events for it; the rest is read by the adapter once Pi exits.
    """

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.answer: dict[str, Any] | None = None
        self.turns = 0
        self.calls = 0  # model calls: assistant messages with usage
        self.final_message = ""
        self.stop_reason = "no_message"  # the last assistant message's `stopReason`
        self.error = ""  # the last assistant message's `errorMessage`, when it ended in error
        self.served_model: str | None = None  # the model the last assistant message naming one names
        self._tokens = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
        self._cost: float | None = None
        self._peak: int | None = None
        self._announced: str | None = None
        self._unknown = UnknownTypes("Pi")

    def events(self, event: dict[str, Any]) -> list[BaseModel]:
        kind = event.get("type")
        out: list[BaseModel] = []
        if kind == "session" and isinstance(sid := event.get("id"), str):
            self.session_id = sid
            if sid != self._announced:
                self._announced = sid
                out.append(SessionEvent(session_id=sid))
        elif kind == "message_end" and isinstance(message := event.get("message"), dict):
            out += self._message(message)
        elif kind == "turn_end":
            self.turns += 1
        elif kind == "tool_execution_start" and isinstance(name := event.get("toolName"), str):
            args = event.get("args")
            out.append(
                ToolCallEvent(
                    id=str(event.get("toolCallId") or ""), name=name, input=args if isinstance(args, dict) else {}
                )
            )
        elif kind == "tool_execution_end":
            out.append(self._tool_end(event))
        elif kind == "auto_retry_start":
            out.append(
                ProgressEvent(
                    text=f"Pi retries the model call (attempt {event.get('attempt')}): {event.get('errorMessage')}"
                )
            )
            out.append(_retry_notice(event))
        elif kind == "compaction_start":
            out.append(ProgressEvent(text=f"Pi compacts the session's context ({event.get('reason')})"))
            out.append(NoticeEvent(notice_type="compaction", text=f"Context compacting ({event.get('reason')})"))
        elif isinstance(kind, str) and kind and kind not in EVENT_TYPES:
            out += self._unknown.events(kind)
        return out

    def _message(self, message: dict[str, Any]) -> list[BaseModel]:
        if message.get("role") != "assistant":
            return []
        out: list[BaseModel] = []
        text = _text(message.get("content"))
        if text:
            self.final_message = text
            out.append(MessageEvent(role="assistant", text=text))
        self.stop_reason = str(message.get("stopReason") or "unknown")
        if isinstance(model := message.get("model"), str) and model:
            self.served_model = model
        error = message.get("errorMessage")
        self.error = error if self.stop_reason == "error" and isinstance(error, str) else ""
        if isinstance(usage := message.get("usage"), dict):
            self.calls += 1
            for key in self._tokens:
                self._tokens[key] += _int(usage, key)
            context = _int(usage, "input") + _int(usage, "cacheRead") + _int(usage, "cacheWrite")
            self._peak = max(self._peak or 0, context)
            cost = usage.get("cost")
            if isinstance(cost, dict) and isinstance(total := cost.get("total"), int | float):
                self._cost = (self._cost or 0.0) + float(total)
            out.append(UsageEvent(usage=self.usage(partial=True)))
        return out

    def _tool_end(self, event: dict[str, Any]) -> BaseModel:
        result = event.get("result")
        result = result if isinstance(result, dict) else {}
        is_error = bool(event.get("isError"))
        if event.get("toolName") == SUBMIT_TOOL and not is_error and isinstance(details := result.get("details"), dict):
            self.answer = details
        return ToolResultEvent(
            id=str(event.get("toolCallId") or ""), output=_text(result.get("content")), is_error=is_error
        )

    def usage(self, *, partial: bool = False) -> Usage:
        """
        Return the session's usage: every model call's tokens and cost summed, turns from `turn_end`.

        `tokens_in` counts every prompt token: Pi's `input` (uncached) plus cache reads and writes. A session that
        made no model call never ran: `Usage()`.
        """
        if not self.calls:
            return Usage()
        cache_read, cache_write = self._tokens["cacheRead"], self._tokens["cacheWrite"]
        return Usage(
            tokens_in=self._tokens["input"] + cache_read + cache_write,
            tokens_out=self._tokens["output"],
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            cost_usd=self._cost,
            partial=partial,
            turns=self.turns,
            peak_context_tokens=self._peak,
        )
