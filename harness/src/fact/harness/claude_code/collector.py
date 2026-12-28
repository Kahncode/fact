"""
Claude Code's stream-json, read into what its session did, and that into the protocol's result.

The final message of a session that gave its structured answer is its reply: the main session's text written after its
last other tool call and before the `StructuredOutput` call that gave the answer (Claude Code's `--json-schema` makes
the answer that tool's input, so the text comes first); without such text, the `result`'s own.

A session can send several `result` messages: Claude Code wakes a stopped session when a background task it started
finishes, and each wake ends with its own `result`. The outcome comes from the last part that gave a structured
answer, else the last: a wakeup after the answer, which ends without one, must not undo it.

What ran is read from the stream too: the `system` `init` message names Claude Code's version
(`claude_code_version`), and each of the main session's assistant messages the model that served it (the last one
when it changed; Claude Code's own `<synthetic>` messages name none).
"""

import json
from collections.abc import Iterable
from typing import Any

from fact.core.claude_usage import LIMIT_TEXT_RE, ClaudeUsage, parse_rate_limit_info
from fact.core.harness_protocol import HarnessResult, SessionEnd, ToolDenial
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.types import Usage
from fact.harness.claude_code.notices import compaction
from fact.harness.claude_code.usage import StreamUsage, process_usage, result_cost
from pydantic import BaseModel, ConfigDict, Field

MAX_TURNS_REASONS = frozenset({"error_max_turns"})  # `result` subtypes meaning the turn limit was hit
ANSWER_TOOL = "StructuredOutput"  # the tool `--json-schema` gives the session, its input the structured answer
REFUSED_STATUS = 401  # `api_error_status` of a `result` whose credential the API refused
# `api_error` values of a `result` that also mean its credential: a revoked token (a 403, as a model the account may not
# use is, so the status alone does not tell), and no login at all
CREDENTIAL_ERRORS = frozenset({"token_revoked", "no_credential"})
SYNTHETIC_MODEL = "<synthetic>"  # the model Claude Code names on a message it wrote itself (an API error's), no model's


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class SessionPart(_Model):
    """One part of a session, as its `result` reported it; `cost_usd` is the session's running total, not the part's."""

    stop_reason: str
    num_turns: int
    cost_usd: float | None = None


class ClaudeResult(_Model):
    """What a Claude Code session did, from its messages and exit code."""

    session_id: str | None
    final_message: str
    is_error: bool
    exit_code: int
    stop_reason: str  # the final `result`'s subtype, such as "success" or "error_max_turns"; "no_result" without one
    num_turns: int = 0  # over the whole session: every part's turns
    parts: list[SessionPart] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)  # what this process consumed (`process_usage`)
    structured_output: dict[str, Any] | None = None
    permission_denials: list[ToolDenial] = Field(default_factory=list)
    usage_windows: ClaudeUsage = Field(default_factory=ClaudeUsage)  # subscription windows the run reported
    limit_refused: bool = False  # the account's usage limit refused the run
    credential_refused: bool = False  # the API refused its credential, or it had none
    model_ms: float | None = None  # `duration_api_ms` summed over every `result`
    harness_version: str | None = None  # Claude Code's version, from its `init` message
    served_model: str | None = None  # the model the main session's last assistant message names
    compacted: str | None = None  # the last compaction's notice text (`/compact`'s, for a command turn)


class Collector:
    """
    Keeps what the result needs from the message stream.

    That is the session id, every `result` message, the main session's usage and peak context, its reply (the text
    before its answer) and the usage windows of every `rate_limit_event` (one with `status: rejected` means the usage
    limit refused the run).

    `fresh` says this process started the session and every message it wrote is read here, so a `result`'s running
    totals are its own: False for a resumed session and for a turn of a live `claude`.
    """

    def __init__(self, *, fresh: bool = True) -> None:
        self.fresh = fresh
        self.session_id: str | None = None
        self.results: list[dict[str, Any]] = []
        self.windows = ClaudeUsage()
        self.rejected = False
        self.stream = StreamUsage()
        self.reply = ""  # the text before the last answer
        self._texts: list[str] = []  # the main session's text since its last tool call
        self.harness_version: str | None = None
        self.served_model: str | None = None
        self.compacted: str | None = None

    def add(self, message: dict[str, Any]) -> None:
        if isinstance(sid := message.get("session_id"), str):
            self.session_id = sid
        self.stream.add(message)
        self.take_init(message)
        if message.get("type") == "assistant" and not message.get("parent_tool_use_id"):
            self._take_text(message)
            self._take_model(message)
        if message.get("type") == "result":
            self.results.append(message)
        elif message.get("type") == "system" and message.get("subtype") == "compact_boundary":
            self.compacted = compaction(message).text
        elif message.get("type") == "rate_limit_event" and isinstance(info := message.get("rate_limit_info"), dict):
            self.windows = self.windows.merge(parse_rate_limit_info(info))
            self.rejected = self.rejected or info.get("status") == "rejected"

    def _take_text(self, message: dict[str, Any]) -> None:
        inner = message.get("message")
        blocks = inner.get("content") if isinstance(inner, dict) else None
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(text := block.get("text"), str) and text.strip():
                self._texts.append(text)
            elif block.get("type") == "tool_use":
                if block.get("name") == ANSWER_TOOL and self._texts:
                    self.reply = "\n\n".join(self._texts)
                self._texts = []

    def take_init(self, message: dict[str, Any]) -> None:
        """Keep Claude Code's version when `message` is its `init` (a live turn reads it before the turn's echo)."""
        version = message.get("claude_code_version")
        if (
            message.get("type") == "system"
            and message.get("subtype") == "init"
            and isinstance(version, str)
            and version
        ):
            self.harness_version = version

    def _take_model(self, message: dict[str, Any]) -> None:
        inner = message.get("message")
        model = inner.get("model") if isinstance(inner, dict) else None
        if isinstance(model, str) and model and model != SYNTHETIC_MODEL:
            self.served_model = model

    def build(self, exit_code: int, stderr: str = "") -> ClaudeResult:
        result = self._build(exit_code, stderr)
        # only a run that failed was cut short: Claude Code may go on after a rejected event (extra usage)
        limited = result.is_error and (self.rejected or bool(LIMIT_TEXT_RE.search(result.final_message)))
        api = [float(m["duration_api_ms"]) for m in self.results if isinstance(m.get("duration_api_ms"), int | float)]
        return result.model_copy(
            update={
                "usage_windows": self.windows,
                "limit_refused": limited,
                "model_ms": sum(api) if api else None,
                "harness_version": self.harness_version,
                "served_model": self.served_model,
                "compacted": self.compacted,
            }
        )

    def _build(self, exit_code: int, stderr: str) -> ClaudeResult:
        if not self.results:
            return ClaudeResult(
                session_id=self.session_id,
                final_message=stderr.strip() or f"claude exited with code {exit_code} without a result message",
                is_error=True,
                exit_code=exit_code,
                stop_reason="no_result",
                usage=self.stream.usage(),
            )
        last = self.results[-1]
        r = next((m for m in reversed(self.results) if _structured(m) is not None), last)
        parts = [part(m) for m in self.results]
        turns = sum(p.num_turns for p in parts)
        text = r.get("result")
        final = text if isinstance(text, str) else "\n".join(str(e) for e in r.get("errors") or [])
        if _structured(r) is not None and self.reply:
            final = self.reply
        return ClaudeResult(
            session_id=last.get("session_id") or self.session_id,
            final_message=final,
            is_error=bool(r.get("is_error")) or exit_code != 0,
            exit_code=exit_code,
            stop_reason=str(r.get("subtype") or "unknown"),
            num_turns=turns,
            parts=parts,
            usage=process_usage(self.results, self.stream, fresh=self.fresh, turns=turns),
            structured_output=_structured(r),
            permission_denials=_denials(r),
            credential_refused=r.get("api_error_status") == REFUSED_STATUS or r.get("api_error") in CREDENTIAL_ERRORS,
        )


def part(result: dict[str, Any]) -> SessionPart:
    return SessionPart(
        stop_reason=str(result.get("subtype") or "unknown"),
        num_turns=int(result.get("num_turns") or 0),
        cost_usd=result_cost(result),
    )


def _structured(result: dict[str, Any]) -> dict[str, Any] | None:
    """Return the final answer matching `--json-schema`, or None when none was asked or the agent never gave one."""
    found = result.get("structured_output")
    return found if isinstance(found, dict) else None


def _denials(result: dict[str, Any]) -> list[ToolDenial]:
    denials = []
    for d in result.get("permission_denials") or []:
        if isinstance(d, dict) and isinstance(name := d.get("tool_name"), str):
            tool_input = d.get("tool_input")
            denials.append(ToolDenial(tool_name=name, tool_input=tool_input if isinstance(tool_input, dict) else {}))
    return denials


def parse_line(line: str) -> dict[str, Any] | None:
    """One stream-json line as a dict, or None for blank or non-JSON lines."""
    try:
        message = json.loads(line)
    except ValueError:
        return None
    return message if isinstance(message, dict) else None


def result_from_messages(
    messages: Iterable[dict[str, Any]], exit_code: int, stderr: str = "", *, fresh: bool = True
) -> ClaudeResult:
    collector = Collector(fresh=fresh)
    for message in messages:
        collector.add(message)
    return collector.build(exit_code, stderr)


def session_end(result: ClaudeResult) -> SessionEnd:
    """
    How the session ended, from the fixed set: the usage limit, the turn limit, the credential, an error, the answer.

    `claude` killed by a signal while this harness lives on (the OOM killer, the agent killing its own CLI) is an
    `error`, retried as before; one the runner asked to stop ends `interrupted` (`fact.harness.stopping`). A worker
    stopping kills the harness with it, so it never writes a result at all.
    """
    if result.limit_refused:
        return "rate_limited"
    if result.stop_reason in MAX_TURNS_REASONS:
        return "no_answer"
    if result.is_error:
        return "credential_error" if result.credential_refused else "error"
    return "answered" if result.structured_output is not None else "no_answer"


def protocol_result(result: ClaudeResult, session_files: list[str], command: str | None = None) -> HarnessResult:
    """
    Return the protocol's result of a session; a usage limit's reset is the latest of the windows that refused it.

    `command` names the command the prompt started with: a turn that ran it without the model (no turn, no answer,
    `/compact`) ends `command`, its compaction's notice as its text, else the `result`'s own, else that it ran.
    """
    resets = max((w.resets_at for w in result.usage_windows.blocked(1.0) if w.resets_at), default=None)
    end = session_end(result)
    final = result.final_message
    if command is not None and end == "no_answer" and result.num_turns == 0 and result.stop_reason != "no_result":
        end, final = "command", result.compacted or final.strip() or f"Ran /{command}"
    peak = result.usage.peak_context_tokens
    return HarnessResult(
        end=end,
        answer=result.structured_output,
        final_message=final,
        session_id=result.session_id,
        session_files=session_files,
        usage=result.usage,
        turn_limit_reached=result.stop_reason in MAX_TURNS_REASONS,
        limit_resets_at=resets if end == "rate_limited" else None,
        denied_tools=result.permission_denials,
        model_time_ms=result.model_ms,
        detail=(
            f"stop reason {result.stop_reason}, {result.num_turns} turns, peak context {peak} tokens,"
            f" exit code {result.exit_code}"
        ),
        usage_windows=SubscriptionUsage(claude=result.usage_windows),
        harness_version=result.harness_version,
        served_model=result.served_model,
    )
