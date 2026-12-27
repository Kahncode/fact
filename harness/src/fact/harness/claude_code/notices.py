"""
Claude Code's stream-json lines about the session rather than its conversation, as fact's `notice` events.

The native names are the CLI's own (captured from `claude -p --output-format stream-json --verbose`, fixtures in
`harness/tests/fixtures/claude_stream_notices.jsonl`): `system` `compact_boundary` (a compaction, its tokens before and
after in `compact_metadata`), `rate_limit_event` (each request's usage windows: `allowed` says nothing,
`allowed_warning` and `rejected` do), `system` `api_retry` (a request Claude Code tries again) and `system`
`task_started` and `task_notification` (a background task's start and end, also given as fields: `BackgroundTask`).
Ticks and progress are dropped as noise (`NOISE`); any other native type is an `unknown` notice, once per type (`fact.harness.notices`).
"""

from datetime import UTC, datetime
from typing import Any

from fact.core.harness_notices import BackgroundTask, BackgroundTaskStatus, BackgroundTaskType
from fact.core.harness_protocol import NoticeEvent
from fact.harness.notices import UnknownTypes
from pydantic import BaseModel

# The native types `EventTranslator` reads for the conversation, the session or the result
TRANSLATED = frozenset({"assistant", "user", "result", "stream_event", "system/init"})
# The native types dropped without a notice: thinking-token counts, status ticks (`requesting`, `compacting`, which the
# `compact_boundary` follows), tool and subagent progress, command lifecycle, keep-alives, and the background task
# list's changes, which repeat what `task_started` and `task_notification` say
NOISE = frozenset(
    {
        "system/thinking_tokens",
        "system/status",
        "tool_progress",
        "system/task_progress",
        "command_lifecycle",
        "system/command_lifecycle",
        "keep_alive",
        "system/task_updated",
        "system/background_tasks_changed",
    }
)
# The native `task_type`s; a `Monitor` call's command runs as a `local_bash` task, so its call tells it apart
_TASK_TYPES: dict[str, BackgroundTaskType] = {
    "local_bash": "command",
    "local_agent": "agent",
    "monitor_mcp": "monitor",
    "monitor_ws": "monitor",
}
_MONITOR_TOOL = "Monitor"
_THOUSAND = 1000
_TEN_THOUSAND = 10_000
_MILLION = 1_000_000


def native_type(message: dict[str, Any]) -> str | None:
    """Return a line's native type, `system/<subtype>` for a `system` line; None for a line without one."""
    kind = message.get("type")
    if not isinstance(kind, str) or not kind:
        return None
    subtype = message.get("subtype")
    return f"{kind}/{subtype}" if kind == "system" and isinstance(subtype, str) and subtype else kind


class NoticeTranslator:
    """Turns each line about the session into its notices; remembers each background task as it started."""

    def __init__(self) -> None:
        self._unknown = UnknownTypes("Claude Code")
        self._tasks: dict[str, BackgroundTask] = {}  # by task id, as each started
        self._monitor_calls: set[str] = set()  # the ids of the `Monitor` tool calls
        self._foreground: set[str] = set()  # the tasks registered in the foreground (a subagent the call waits on)

    def events(self, message: dict[str, Any]) -> list[BaseModel]:
        native = native_type(message)
        if native == "assistant":
            self._monitor_calls.update(_monitor_calls(message))
        if native is None or native in TRANSLATED or native in NOISE:
            return []
        parent = message.get("parent_tool_use_id")
        parent_id = parent if isinstance(parent, str) and parent else None
        notice: NoticeEvent | None
        match native:
            case "system/compact_boundary":
                notice = compaction(message)
            case "rate_limit_event":
                notice = _rate_limit(message)
            case "system/api_retry":
                notice = _api_retry(message)
            case "system/task_started":
                notice = self._task_started(message)
            case "system/task_notification":
                notice = self._task_ended(message)
            case _:
                return self._unknown.events(native)
        return [] if notice is None else [notice.model_copy(update={"parent_id": parent_id})]

    def _task_started(self, message: dict[str, Any]) -> NoticeEvent | None:
        task_id = str(message.get("task_id") or "")
        description = str(message.get("description") or "")
        if message.get("is_backgrounded") is False:  # a subagent the call waits on: its tool call shows it
            self._foreground.add(task_id)
            return None
        task = self._task(message, task_id, "started", description)
        if task is not None:
            self._tasks[task_id] = task
        text = _task_text("started", description, task_id)
        return NoticeEvent(notice_type="background_task", text=text, background_task=task)

    def _task_ended(self, message: dict[str, Any]) -> NoticeEvent | None:
        task_id = str(message.get("task_id") or "")
        if task_id in self._foreground:
            return None
        status = str(message.get("status") or "finished")
        started = self._tasks.get(task_id)
        known = started.description if started else ""
        description = str(message.get("description") or known or message.get("summary") or "")
        return NoticeEvent(
            notice_type="background_task",
            severity="warning" if status == "failed" else "info",
            text=_task_text(status, description, task_id),
            background_task=self._task(message, task_id, _task_status(status), description),
        )

    def _task(
        self, message: dict[str, Any], task_id: str, status: BackgroundTaskStatus, description: str
    ) -> BackgroundTask | None:
        """Return the task a start or end line tells of, what an end leaves out taken from its start."""
        if not task_id:
            return None
        if started := self._tasks.get(task_id):
            return started.model_copy(update={"task_status": status, "description": description})
        call_id = str(message.get("tool_use_id") or "") or None
        native = str(message.get("task_type") or "")
        task_type = "monitor" if call_id in self._monitor_calls else _TASK_TYPES.get(native, "other")
        return BackgroundTask(
            task_id=task_id, task_type=task_type, task_status=status, description=description, tool_call_id=call_id
        )


def _monitor_calls(message: dict[str, Any]) -> list[str]:
    body = message.get("message")
    content = body.get("content") if isinstance(body, dict) else None
    return [
        str(block.get("id"))
        for block in (content if isinstance(content, list) else [])
        if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == _MONITOR_TOOL
    ]


def _task_status(native: str) -> BackgroundTaskStatus:
    """Return an end's status; anything but done or failed (`stopped`, `killed`) is stopped."""
    if native in {"completed", "finished"}:
        return "completed"
    return "failed" if native == "failed" else "stopped"


def _task_text(status: str, description: str, task_id: str) -> str:
    text = f"Background task {status}"
    if description:
        text += f": {description}"
    return f"{text} (task {task_id})" if task_id else text


def compaction(message: dict[str, Any]) -> NoticeEvent:
    """Say a `system` `compact_boundary`: its tokens before and after (`Context compacted · 182K → 2.7K tokens`)."""
    meta = message.get("compact_metadata")
    meta = meta if isinstance(meta, dict) else {}
    before, after = meta.get("pre_tokens"), meta.get("post_tokens")
    text = "Context compacted"
    if isinstance(before, int) and isinstance(after, int):
        text += f" · {_tokens(before)} → {_tokens(after)} tokens"
    elif isinstance(before, int):
        text += f" · {_tokens(before)} tokens before"
    return NoticeEvent(notice_type="compaction", text=text)


def _rate_limit(message: dict[str, Any]) -> NoticeEvent | None:
    info = message.get("rate_limit_info")
    info = info if isinstance(info, dict) else {}
    status = info.get("status")
    if status not in {"allowed_warning", "rejected"}:  # `allowed` comes with every request
        return None
    window = str(info.get("rateLimitType") or "").replace("_", "-")
    resets = _reset(info.get("resetsAt"))
    if status == "rejected":
        text = f"Usage limit reached{f' ({window})' if window else ''}{resets}"
        return NoticeEvent(notice_type="rate_limit", severity="error", text=text)
    used = _utilization(info, str(info.get("rateLimitType") or ""))
    text = f"Close to the {window + ' ' if window else ''}usage limit{used}{resets}"
    return NoticeEvent(notice_type="rate_limit", severity="warning", text=text)


def _api_retry(message: dict[str, Any]) -> NoticeEvent:
    error = str(message.get("error") or "unknown")
    status = message.get("error_status")
    delay = message.get("retry_delay_ms")
    attempt, most = message.get("attempt"), message.get("max_retries")
    if error == "rate_limit":
        text = "Rate limited"
    else:
        text = f"API request failed ({error}{f', {status}' if isinstance(status, int) else ''})"
    if isinstance(delay, int | float):
        text += f" · retrying in {max(1, round(delay / 1000))} s"
    if isinstance(attempt, int) and isinstance(most, int):
        text += f" (attempt {attempt} of {most})"
    return NoticeEvent(notice_type="api_retry", severity="warning", text=text)


def _utilization(info: dict[str, Any], window: str) -> str:
    windows = info.get("unifiedWindows")
    own = windows.get(window) if isinstance(windows, dict) else None
    used = own.get("utilization") if isinstance(own, dict) else info.get("utilization")
    return f" ({round(used * 100)} % used)" if isinstance(used, int | float) else ""


def _reset(at: object) -> str:
    if not isinstance(at, int | float) or isinstance(at, bool):
        return ""
    return f" · resets {datetime.fromtimestamp(at, UTC).strftime('%Y-%m-%d %H:%M')} UTC"


def _tokens(count: int) -> str:
    if count >= _MILLION:
        return f"{count / _MILLION:.1f}M"
    if count >= _TEN_THOUSAND:
        return f"{round(count / _THOUSAND)}K"
    if count >= _THOUSAND:
        return f"{count / _THOUSAND:.1f}K"
    return str(count)
