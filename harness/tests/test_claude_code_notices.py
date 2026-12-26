"""`fact-harness claude-code`: the session's notices from real stream-json lines (`claude_stream_notices.jsonl`)."""

from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import NoticeEvent, ProgressEvent
from fact.harness.claude_code.collector import Collector, parse_line
from fact.harness.claude_code.events import EventTranslator
from pydantic import BaseModel

# Captured from Claude Code 2.1.336's `-p --output-format stream-json --verbose`: a 429 retry, a `/compact`, a
# background `Bash` call, beside the recorded `rate_limit_event`s and `thinking_tokens` of the other fixtures
NOTICES_STREAM = Path(__file__).parent / "fixtures" / "claude_stream_notices.jsonl"


def _events(messages: list[dict[str, Any]]) -> list[BaseModel]:
    collector = Collector()
    translator = EventTranslator(collector)
    out: list[BaseModel] = []
    for message in messages:
        collector.add(message)
        out += translator.events(message)
    return out


def _stream() -> list[dict[str, Any]]:
    lines = NOTICES_STREAM.read_text(encoding="utf-8").splitlines()
    return [m for line in lines if (m := parse_line(line)) is not None]


def test_the_cli_s_session_lines_become_notices_and_its_noise_none() -> None:
    notices = [(e.notice_type, e.severity, e.text) for e in _events(_stream()) if isinstance(e, NoticeEvent)]

    assert notices == [
        ("api_retry", "warning", "Rate limited · retrying in 1 s (attempt 1 of 2)"),
        ("rate_limit", "warning", "Close to the five-hour usage limit (97 % used) · resets 2026-11-25 05:30 UTC"),
        ("compaction", "info", "Context compacted · 182K → 2.7K tokens"),
        ("background_task", "info", "Background task started: pnpm e2e (task b33ru3lu0)"),
        ("background_task", "info", "Background task completed: pnpm e2e (task b33ru3lu0)"),
        ("rate_limit", "error", "Usage limit reached (five-hour) · resets 2026-11-25 05:30 UTC"),
    ]


def test_a_background_task_s_start_and_end_carry_it_as_fields() -> None:
    tasks = [e.background_task for e in _events(_stream()) if isinstance(e, NoticeEvent) and e.background_task]

    command = {"task_id": "b33ru3lu0", "task_type": "command", "description": "pnpm e2e", "tool_call_id": "toolu_bg1"}
    assert [t.model_dump() for t in tasks] == [
        command | {"task_status": "started"},
        command | {"task_status": "completed"},
    ]


@pytest.mark.parametrize(
    ("tool", "native_type", "native_status", "task_type", "task_status"),
    [
        ("Agent", "local_agent", "failed", "agent", "failed"),
        ("Monitor", "local_bash", "stopped", "monitor", "stopped"),
        ("Workflow", "local_workflow", "killed", "other", "stopped"),
    ],
)
def test_a_task_s_type_comes_from_its_line_and_call_and_its_end_from_its_status(
    tool: str, native_type: str, native_status: str, task_type: str, task_status: str
) -> None:
    call = {"type": "tool_use", "id": "toolu_1", "name": tool, "input": {}}
    task = {"type": "system", "task_id": "a1"}
    lines = [
        {"type": "assistant", "message": {"content": [call]}},
        task | {"subtype": "task_started", "task_type": native_type, "tool_use_id": "toolu_1", "description": "watch"},
        task | {"subtype": "task_notification", "status": native_status},
    ]

    ended = [e.background_task for e in _events(lines) if isinstance(e, NoticeEvent)][-1]

    assert ended is not None
    assert (ended.task_type, ended.task_status, ended.tool_call_id) == (task_type, task_status, "toolu_1")


def test_an_unknown_native_type_is_one_notice_and_one_log_warning_however_often_it_comes() -> None:
    line = {"type": "system", "subtype": "vcs_state_changed", "session_id": "s1"}
    events = _events([line, line, {"type": "tool_use_summary", "summary": "x"}])

    unknown = [e for e in events if isinstance(e, NoticeEvent)]
    assert [(e.notice_type, e.native_type) for e in unknown] == [
        ("unknown", "system/vcs_state_changed"),
        ("unknown", "tool_use_summary"),
    ]
    assert unknown[0].text == "Not understood yet: system/vcs_state_changed"
    warnings = [e.text for e in events if isinstance(e, ProgressEvent)]
    assert [w.split(",")[0] for w in warnings] == [
        "warning harness_unknown_message: Claude Code sent system/vcs_state_changed",
        "warning harness_unknown_message: Claude Code sent tool_use_summary",
    ]


def test_noise_and_foreground_subagent_tasks_give_no_notice() -> None:
    noise = [
        {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 50},
        {"type": "system", "subtype": "status", "status": "requesting"},
        {"type": "tool_progress", "tool_use_id": "t1", "elapsed_time_seconds": 2},
        {"type": "system", "subtype": "task_progress", "task_id": "a1", "description": "Running git ls-files"},
        {"type": "command_lifecycle", "state": "started"},
        {"type": "keep_alive"},
        {"type": "stream_event", "event": {"type": "message_start"}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "rateLimitType": "five_hour"}},
        {
            "type": "system",
            "subtype": "task_started",
            "task_id": "a1",
            "description": "Explore",
            "is_backgrounded": False,
        },
        {"type": "system", "subtype": "task_notification", "task_id": "a1", "status": "completed", "summary": "done"},
    ]

    assert [e for e in _events(noise) if isinstance(e, NoticeEvent | ProgressEvent)] == []


def test_a_subagent_s_notice_names_the_call_it_runs_under() -> None:
    line = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "retry_delay_ms": 500}
    line |= {"error_status": 529, "error": "overloaded", "parent_tool_use_id": "agent_1"}

    (notice,) = [e for e in _events([line]) if isinstance(e, NoticeEvent)]

    assert notice.parent_id == "agent_1"
    assert notice.text == "API request failed (overloaded, 529) · retrying in 1 s (attempt 1 of 10)"
