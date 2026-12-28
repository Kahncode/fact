"""
`codex exec --json`'s events (`codex-rs/exec/src/exec_events.rs`) as fact's transcript events, and what the result needs.

`thread.started` names the session; `item.started` and `item.completed` carry the agent's messages and its tool calls
(commands, file changes, MCP and collaboration tools, web searches), each call once with its result once completed;
`turn.completed` carries the session's usage, `turn.failed` and `error` what stopped it. With `--output-schema` the
final agent message is the structured answer, as JSON.

A `tool_call` item is an attempt Codex tells nothing of but the tool's name, so its call and result are empty. `exec`
is passed over: it runs a script whose commands, file changes and other calls are items of their own. A
`sub_agent_activity` stands in for the call that messaged or interrupted a subagent, so it is a call too.

`error`, an `error` item and `turn.failed` are each a progress line and a notice: a reconnect Codex makes itself is an
`api_retry` warning, a usage or rate limit (`LIMIT_RE`, as `rate_limited` reads it) a `rate_limit` error, anything else
a failed request (`api_retry`, `error`). An event or item type not read here is an `unknown` notice, once per type.
"""

import json
import re
from pathlib import Path
from typing import Any

from fact.core.harness_protocol import (
    MessageEvent,
    NoticeEvent,
    ProgressEvent,
    SessionEvent,
    ToolCallEvent,
    ToolDenial,
    ToolResultEvent,
    UsageEvent,
)
from fact.core.types import Usage
from fact.harness.codex.sessions import Earlier, rollout_usage, session_file, since, tokens
from fact.harness.notices import UnknownTypes
from pydantic import BaseModel

# How Codex says the API refused its key (`401 Unauthorized`, OpenAI's `invalid_api_key`) or that no login is there
CREDENTIAL_RE = re.compile(r"401 Unauthorized|invalid_api_key|incorrect api key|not logged in", re.IGNORECASE)
# How Codex says a usage or rate limit refused it: a plan's usage limit, a 429 after its retries, an exhausted quota
LIMIT_RE = re.compile(
    r"usage limit|usage_limit_reached|429 Too Many Requests|rate limit|quota exceeded|insufficient_quota", re.IGNORECASE
)
# How Codex says it tries a request again itself (`Reconnecting... 1/5 (stream disconnected ...)`)
RETRY_RE = re.compile(r"reconnecting|retrying", re.IGNORECASE)
# The event and item types read or knowingly passed over (an item's reasoning, a turn's start)
EVENT_TYPES = frozenset(
    {"thread.started", "turn.started", "turn.completed", "turn.failed", "error"}
    | {"item.started", "item.updated", "item.completed"}
)
ITEM_TYPES = frozenset(
    {"agent_message", "reasoning", "command_execution", "file_change", "mcp_tool_call", "collab_tool_call"}
    | {"web_search", "todo_list", "error", "tool_call", "function_call_output", "hook_prompt", "sub_agent_activity"}
)
# What the agent wrote or did, `exec` and a subagent's end included: a function's output and a hook's prompt are given
# to the session, not done by it
WORK_ITEMS = ITEM_TYPES - {"reasoning", "todo_list", "error", "function_call_output", "hook_prompt"}
SHELL = "shell"  # the tool name of a command Codex ran
APPLY_PATCH = "apply_patch"  # the tool name of the file changes Codex made
EXEC = "exec"  # the `tool_call` that wraps the calls of a script, each an item of its own


class Collector:
    """Keeps what the result needs from the events: the session id, the last agent message, usage, failures, denials."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.last_message: str | None = None
        self.previous_message: str | None = None  # the one before it: the reply, when the last is the answer
        self.usage: dict[str, Any] | None = None  # the last `turn.completed`'s: the session's whole
        self.turns_completed = 0
        self.failure: str | None = None  # what stopped the session: `turn.failed`'s message, else the last `error`'s
        self.denials: list[ToolDenial] = []
        self.worked = False  # the agent wrote or ran something: another try resumes the session, never starts it over

    def add(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        reported = event.get("item")
        item = reported if isinstance(reported, dict) else {}
        self.worked = self.worked or item.get("type") in WORK_ITEMS
        if kind == "thread.started" and isinstance(tid := event.get("thread_id"), str):
            self.session_id = tid
        elif kind == "turn.completed":
            self.turns_completed += 1
            self.failure = None  # an `error` it recovered from (a reconnect) stopped nothing
            if isinstance(usage := event.get("usage"), dict):
                self.usage = usage
        elif kind == "turn.failed":
            error = event.get("error")
            self.failure = str(error.get("message") or "") if isinstance(error, dict) else "turn failed"
        elif kind == "error":
            self.failure = str(event.get("message") or "")
        elif kind == "item.completed" and item.get("type") == "agent_message" and isinstance(item.get("text"), str):
            self.previous_message, self.last_message = self.last_message, item["text"]
        elif kind == "item.completed" and item.get("type") == "command_execution" and item.get("status") == "declined":
            self.denials.append(ToolDenial(tool_name=SHELL, tool_input={"command": str(item.get("command") or "")}))


class EventTranslator:
    """
    Turns each Codex event into fact's events, a tool call once however many times its item is reported.

    A `turn.completed`'s usage is the thread's whole: on a resume, its `usage` event is that less what the session's
    file held before (`earlier`), so a step cut short records only this invocation's tokens. Its cost is estimated from
    the session's file in the Codex home `home`, unknown without one.
    """

    def __init__(self, earlier: Earlier | None = None, home: Path | None = None) -> None:
        self._earlier = earlier
        self._home = home
        self._session_id: str | None = None
        self._called: set[str] = set()
        self._done: set[str] = set()
        self._unknown = UnknownTypes("Codex")

    def events(self, event: dict[str, Any]) -> list[BaseModel]:
        kind = event.get("type")
        if kind in {"thread.started", "turn.completed", "turn.failed", "error"}:
            return self._session(event, kind)
        if not isinstance(kind, str) or kind not in EVENT_TYPES:
            return self._unknown.events(kind) if isinstance(kind, str) and kind else []
        item = event.get("item")
        if not isinstance(item, dict) or kind not in {"item.started", "item.updated", "item.completed"}:
            return []
        if isinstance(item_type := item.get("type"), str) and item_type not in ITEM_TYPES:
            return self._unknown.events(f"item/{item_type}")
        return self._item(item, completed=kind == "item.completed")

    def _session(self, event: dict[str, Any], kind: str) -> list[BaseModel]:
        """Return the events of what happened to the session: its id, a turn's usage or failure, an error."""
        if kind == "thread.started" and isinstance(tid := event.get("thread_id"), str):
            self._session_id = tid
            return [SessionEvent(session_id=tid)]
        if kind == "turn.completed" and isinstance(usage := event.get("usage"), dict):
            own = tokens(since(usage, self._earlier)).model_copy(update={"cost_usd": self._cost()})
            return [UsageEvent(usage=own), ProgressEvent(text=f"turn completed: {_usage_line(own)}")]
        if kind == "turn.failed":
            error = event.get("error")
            message = str(error.get("message") if isinstance(error, dict) else error)
            return [ProgressEvent(text=f"turn failed: {message}"), _error_notice(message, failed=True)]
        if kind == "error":
            message = str(event.get("message"))
            return [ProgressEvent(text=f"error: {message}"), _error_notice(message)]
        return []

    def _cost(self) -> float | None:
        if self._home is None or self._session_id is None:
            return None
        recorded = rollout_usage(session_file(self._home, self._session_id), self._earlier)
        return recorded.cost_usd if recorded is not None else None

    def _item(self, item: dict[str, Any], *, completed: bool) -> list[BaseModel]:
        item_id = str(item.get("id") or "")
        kind = item.get("type")
        if kind == "agent_message":
            text = item.get("text")
            return [MessageEvent(role="assistant", text=text)] if completed and isinstance(text, str) else []
        if kind == "error":
            message = str(item.get("message"))
            return [ProgressEvent(text=f"error: {message}"), _error_notice(message)] if completed else []
        if kind == "todo_list":
            return [] if completed else [ProgressEvent(text=_plan(item))]
        if (line := _log_line(item)) is not None:
            return [ProgressEvent(text=line)] if completed else []
        call = _call(item)
        if call is None:
            return []
        out: list[BaseModel] = []
        if item_id not in self._called:
            self._called.add(item_id)
            out.append(ToolCallEvent(id=item_id, name=call[0], input=call[1]))
        if completed and item_id not in self._done:
            self._done.add(item_id)
            out.append(_result(item_id, item))
        return out


def _error_notice(message: str, *, failed: bool = False) -> NoticeEvent:
    """Return the notice of an error Codex reported: its own retry, a limit, else a request that failed."""
    if not failed and RETRY_RE.search(message):
        return NoticeEvent(notice_type="api_retry", severity="warning", text=message)
    if LIMIT_RE.search(message):
        return NoticeEvent(notice_type="rate_limit", severity="error", text=f"Rate limited: {message}")
    prefix = "Turn failed" if failed else "Request failed"
    return NoticeEvent(notice_type="api_retry", severity="error", text=f"{prefix}: {message}")


def _log_line(item: dict[str, Any]) -> str | None:
    """
    Return the step's log line of an item that is neither a call nor a message, None for any other.

    No transcript event fits these: Codex leaves out the text of a function's output and of a hook's prompt, and does
    not say which subagent finished, which a `background_task` notice has to name.
    """
    item_type = item.get("type")
    if item_type == "function_call_output":
        return f"the session was given the output of {item.get('name')}"
    if item_type == "hook_prompt":
        return "a hook gave the session a prompt"
    if item_type == "sub_agent_activity" and item.get("kind") == "completed":
        return "a subagent finished"
    return None


def _call(item: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Return a tool item's name and input, or None when the item is no call of its own (reasoning, `exec`)."""
    kind = item.get("type")
    if kind == "command_execution":
        return SHELL, {"command": item.get("command")}
    if kind == "file_change":
        return APPLY_PATCH, {"changes": item.get("changes") or []}
    if kind == "mcp_tool_call":
        arguments = item.get("arguments")
        return f"{item.get('server')}.{item.get('tool')}", arguments if isinstance(arguments, dict) else {}
    if kind == "collab_tool_call":
        return f"collab.{item.get('tool')}", {"prompt": item.get("prompt"), "to": item.get("receiver_thread_ids")}
    if kind == "web_search":
        return "web_search", {"query": item.get("query")}
    name = _bare_name(item)
    return None if name is None else (name, {})


def _bare_name(item: dict[str, Any]) -> str | None:
    """Return the name of a call Codex sends without input, output or status; None for `exec` and any other item."""
    item_type = item.get("type")
    if item_type == "tool_call" and item.get("tool") != EXEC:
        return str(item.get("tool"))
    return f"collab.{item.get('kind')}" if item_type == "sub_agent_activity" else None


def _result(item_id: str, item: dict[str, Any]) -> ToolResultEvent:
    kind = item.get("type")
    status = item.get("status")
    if kind == "command_execution":
        failed = status != "completed" or item.get("exit_code") not in (0, None)
        return ToolResultEvent(id=item_id, output=str(item.get("aggregated_output") or ""), is_error=failed)
    if kind == "file_change":
        changes = [f"{c.get('kind')} {c.get('path')}" for c in item.get("changes") or [] if isinstance(c, dict)]
        return ToolResultEvent(id=item_id, output="\n".join(changes), is_error=status == "failed")
    if kind == "mcp_tool_call":
        error = item.get("error")
        if isinstance(error, dict):
            return ToolResultEvent(id=item_id, output=str(error.get("message") or ""), is_error=True)
        result = item.get("result")
        content = result.get("content") if isinstance(result, dict) else None
        return ToolResultEvent(id=item_id, output=_text(content), is_error=status == "failed")
    if kind == "web_search":
        return ToolResultEvent(id=item_id, output=_text(item.get("results")))
    # any other call but a collaboration tool's came with neither an output nor a status (`_bare_name`)
    output = json.dumps(item.get("agents_states") or {}) if kind == "collab_tool_call" else ""
    return ToolResultEvent(id=item_id, output=output, is_error=status == "failed")


def _text(content: Any) -> str:  # noqa: ANN401 - MCP content blocks, search results
    if not isinstance(content, list):
        return ""
    texts = [
        b.get("text") if isinstance(b, dict) and isinstance(b.get("text"), str) else json.dumps(b) for b in content
    ]
    return "\n".join(texts)


def _plan(item: dict[str, Any]) -> str:
    steps = [i for i in item.get("items") or [] if isinstance(i, dict)]
    return "plan: " + "; ".join(f"[{'x' if s.get('completed') else ' '}] {s.get('text')}" for s in steps)


def _usage_line(usage: Usage) -> str:
    cost = "unknown" if usage.cost_usd is None else f"${usage.cost_usd:.4f}"
    return f"{usage.tokens_in} tokens in ({usage.cache_read_tokens} cached), {usage.tokens_out} out, cost {cost}"


def parse_line(line: str) -> dict[str, Any] | None:
    """One `--json` line as a dict, or None for blank or non-JSON lines."""
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None
