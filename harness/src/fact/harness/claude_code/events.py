"""
Claude Code's stream-json messages as fact's transcript events (`fact.core.harness_protocol`).

The session id once known; the agent's text as it is written from the main session's partial messages
(`stream_event` text deltas, `--include-partial-messages`), and so is its answer's `reply`, decoded from the partial
input of its `StructuredOutput` call (`input_json_delta`, `fact.harness.claude_code.reply_stream`), then its text and tool calls whole from `assistant`
messages, tool results from `user` ones, each a subagent's naming the tool call it runs under (`parent_id`, the
stream's `parent_tool_use_id`); the session's folder (`cwd`, from its `init` message) with its id; the usage so far each time it changes (what a step cut short records); a
progress line per `result` (a session Claude Code woke again sends one per part); and the session's notices
(compaction, rate limits, retries, background tasks, native types not translated yet: `fact.harness.claude_code.notices`).
"""

import json
from typing import Any

from fact.core.harness_protocol import (
    MessageEvent,
    ProgressEvent,
    SessionEvent,
    TextDeltaEvent,
    ToolCallEvent,
    ToolResultEvent,
    UsageEvent,
)
from fact.core.types import Usage
from fact.harness.claude_code.collector import ANSWER_TOOL, Collector, part
from fact.harness.claude_code.notices import NoticeTranslator
from fact.harness.claude_code.reply_stream import ReplyStream
from pydantic import BaseModel


class EventTranslator:
    """Turns each message into its events; `collector` is the one the message was added to first."""

    def __init__(self, collector: Collector) -> None:
        self._collector = collector
        self._session: str | None = None
        self._cwd: str | None = None
        self._usage: Usage | None = None
        self._results = 0
        self._notices = NoticeTranslator()
        self._replies: dict[int, ReplyStream] = {}  # the main session's `StructuredOutput` blocks, by index

    def events(self, message: dict[str, Any]) -> list[BaseModel]:
        out: list[BaseModel] = []
        if isinstance(cwd := message.get("cwd"), str) and cwd:
            self._cwd = cwd
        if (sid := self._collector.session_id) is not None and sid != self._session:
            self._session = sid
            out.append(SessionEvent(session_id=sid, cwd=self._cwd))
        message_type = message.get("type")
        content = _content(message)
        parent = message.get("parent_tool_use_id")
        parent_id = parent if isinstance(parent, str) and parent else None
        if message_type == "assistant":
            out += [e for block in content if (e := _assistant_block(block, parent_id)) is not None]
            if (usage := self._collector.stream.usage()) != self._usage:
                self._usage = usage
                out.append(UsageEvent(usage=usage))
        elif message_type == "stream_event":
            if (delta := _text_delta(message) or self._reply_delta(message)) is not None:
                out.append(TextDeltaEvent(text=delta))
        elif message_type == "user":
            out += [e for block in content if (e := _tool_result(block, parent_id)) is not None]
        elif message_type == "result":
            self._results += 1
            p = part(message)
            cost = "unknown" if p.cost_usd is None else f"${p.cost_usd:.4f}"
            text = f"result {self._results}: {p.stop_reason}, {p.num_turns} turns, session cost {cost}"
            out.append(ProgressEvent(text=text))
        out += self._notices.events(message)
        return out

    def _reply_delta(self, message: dict[str, Any]) -> str | None:
        """Return the text a main-session partial message adds to its answer's `reply`; None when it adds none."""
        event = message.get("event")
        if message.get("parent_tool_use_id") or not isinstance(event, dict):
            return None
        index = event.get("index")
        kind = event.get("type")
        if kind == "message_start":
            self._replies.clear()
        elif kind == "content_block_start" and isinstance(index, int):
            block = event.get("content_block")
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == ANSWER_TOOL:
                self._replies[index] = ReplyStream()
        elif kind == "content_block_stop" and isinstance(index, int):
            self._replies.pop(index, None)
        elif kind == "content_block_delta" and isinstance(index, int) and (stream := self._replies.get(index)):
            delta = event.get("delta")
            if isinstance(delta, dict) and isinstance(piece := delta.get("partial_json"), str):
                return stream.feed(piece) or None
        return None


def is_partial(message: dict[str, Any] | None) -> bool:
    """Whether a stream-json message is a partial one (`stream_event`), which the whole message follows."""
    return message is not None and message.get("type") == "stream_event"


def _text_delta(message: dict[str, Any]) -> str | None:
    """Return the text a main-session `content_block_delta` adds; None for any other partial message."""
    event = message.get("event")
    if message.get("parent_tool_use_id") or not isinstance(event, dict) or event.get("type") != "content_block_delta":
        return None
    delta = event.get("delta")
    if not isinstance(delta, dict) or delta.get("type") != "text_delta":
        return None
    text = delta.get("text")
    return text if isinstance(text, str) and text else None


def _content(message: dict[str, Any]) -> list[dict[str, Any]]:
    inner = message.get("message")
    blocks = inner.get("content") if isinstance(inner, dict) else None
    return [b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else []


def _assistant_block(block: dict[str, Any], parent_id: str | None) -> BaseModel | None:
    if block.get("type") == "text" and isinstance(text := block.get("text"), str):
        return MessageEvent(role="assistant", text=text, parent_id=parent_id)
    if block.get("type") == "tool_use" and isinstance(name := block.get("name"), str):
        tool_input = block.get("input")
        return ToolCallEvent(
            id=str(block.get("id") or ""),
            name=name,
            input=tool_input if isinstance(tool_input, dict) else {},
            parent_id=parent_id,
        )
    return None


def _tool_result(block: dict[str, Any], parent_id: str | None) -> BaseModel | None:
    if block.get("type") != "tool_result":
        return None
    return ToolResultEvent(
        id=str(block.get("tool_use_id") or ""),
        output=_text(block.get("content")),
        is_error=bool(block.get("is_error")),
        parent_id=parent_id,
    )


def _text(content: Any) -> str:  # noqa: ANN401 - a string or a list of content blocks
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text") for b in content if isinstance(b, dict)]
        return "\n".join(p for p in parts if isinstance(p, str))
    return "" if content is None else json.dumps(content)
