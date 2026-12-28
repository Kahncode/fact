"""`fact-harness codex`: the session's notices from recorded `codex exec --json` streams."""

from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import NoticeEvent, ProgressEvent, ToolCallEvent, ToolResultEvent
from fact.harness.codex.stream import Collector, EventTranslator, parse_line
from pydantic import BaseModel

FIXTURES = Path(__file__).parent / "fixtures"


def _events(stream: list[dict[str, Any]]) -> list[BaseModel]:
    translator = EventTranslator()
    return [e for event in stream for e in translator.events(event)]


def _fixture(name: str) -> list[dict[str, Any]]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [e for line in lines if (e := parse_line(line)) is not None]


def _notices(events: list[BaseModel]) -> list[tuple[str, str]]:
    return [(e.notice_type, e.severity) for e in events if isinstance(e, NoticeEvent)]


def test_a_reconnect_is_a_retry_and_a_failed_turn_at_a_limit_a_refused_rate_limit() -> None:
    assert _notices(_events(_fixture("codex_stream_ok.jsonl"))) == [("api_retry", "warning")]
    events = _events(_fixture("codex_stream_rate_limited.jsonl"))
    (notice,) = [e for e in events if isinstance(e, NoticeEvent)]
    assert (notice.notice_type, notice.severity) == ("rate_limit", "error")
    assert notice.text.startswith("Rate limited: exceeded retry limit, last status: 429")
    assert any(isinstance(e, ProgressEvent) and e.text.startswith("turn failed:") for e in events)


def test_a_usage_limit_error_and_a_refused_key_are_error_notices() -> None:
    assert _notices(_events(_fixture("codex_stream_usage_limit.jsonl"))) == [
        ("rate_limit", "error"),
        ("rate_limit", "error"),
    ]
    assert _notices(_events(_fixture("codex_stream_unauthorized.jsonl"))) == [
        ("api_retry", "warning"),
        ("api_retry", "error"),
        ("api_retry", "error"),
    ]


def test_an_unknown_event_or_item_type_is_one_notice_and_one_log_warning_each() -> None:
    stream = [
        {"type": "thread.compacted", "thread_id": "t"},
        {"type": "thread.compacted", "thread_id": "t"},
        {"type": "item.started", "item": {"id": "i1", "type": "image_view", "path": "a.png"}},
        {"type": "item.completed", "item": {"id": "i1", "type": "image_view", "path": "a.png"}},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"id": "i2", "type": "reasoning", "text": "thinking"}},
    ]
    events = _events(stream)

    assert [(e.notice_type, e.native_type) for e in events if isinstance(e, NoticeEvent)] == [
        ("unknown", "thread.compacted"),
        ("unknown", "item/image_view"),
    ]
    warnings = [e.text for e in events if isinstance(e, ProgressEvent)]
    assert warnings == [
        "warning harness_unknown_message: Codex sent thread.compacted, which fact does not translate yet",
        "warning harness_unknown_message: Codex sent item/image_view, which fact does not translate yet",
    ]


def _item(event: str, item_id: str, item_type: str, **fields: Any) -> dict[str, Any]:  # noqa: ANN401
    return {"type": f"item.{event}", "item": {"id": item_id, "type": item_type, **fields}}


def test_exec_adds_no_row_around_the_command_and_the_file_change_it_wraps() -> None:
    command = {"command": "ls", "aggregated_output": "a.py", "exit_code": 0, "status": "completed"}
    changes = {"changes": [{"path": "a.py", "kind": "update"}], "status": "completed"}
    events = _events(
        [
            _item("started", "item_0", "tool_call", tool="exec"),
            _item("started", "item_1", "command_execution", command="ls", status="in_progress"),
            _item("completed", "item_1", "command_execution", **command),
            _item("completed", "item_0", "tool_call", tool="exec"),
            _item("started", "item_2", "tool_call", tool="exec"),
            _item("completed", "item_3", "file_change", **changes),
            _item("completed", "item_2", "tool_call", tool="exec"),
        ]
    )

    assert [(e.id, e.name) for e in events if isinstance(e, ToolCallEvent)] == [
        ("item_1", "shell"),
        ("item_3", "apply_patch"),
    ]
    assert not [e for e in events if isinstance(e, NoticeEvent | ProgressEvent)]


@pytest.mark.parametrize("sent", [["completed"], ["started", "completed"]])
@pytest.mark.parametrize(
    ("item_type", "fields", "name"),
    [
        ("tool_call", {"tool": "view_image"}, "view_image"),
        ("sub_agent_activity", {"kind": "interacted"}, "collab.interacted"),
        ("sub_agent_activity", {"kind": "interrupted"}, "collab.interrupted"),
    ],
)
def test_a_tool_attempt_without_details_is_one_call_with_an_empty_result(
    sent: list[str], item_type: str, fields: dict[str, Any], name: str
) -> None:
    events = _events([_item(event, "item_0", item_type, **fields) for event in sent])

    assert events == [ToolCallEvent(id="item_0", name=name), ToolResultEvent(id="item_0")]


@pytest.mark.parametrize(
    ("item_type", "fields", "worked"),
    [
        ("function_call_output", {"name": "agent.automation"}, False),
        ("hook_prompt", {}, False),
        ("sub_agent_activity", {"kind": "completed"}, True),
        ("tool_call", {"tool": "exec"}, True),
    ],
)
def test_an_item_that_is_no_row_is_no_warning_and_only_the_agent_s_own_counts_as_work(
    item_type: str, fields: dict[str, Any], *, worked: bool
) -> None:
    stream = [_item(event, "item_0", item_type, **fields) for event in ("started", "completed")]
    collector = Collector()
    for event in stream:
        collector.add(event)

    events = _events(stream)
    assert all(isinstance(e, ProgressEvent) and "harness_unknown_message" not in e.text for e in events)
    assert len(events) == (0 if item_type == "tool_call" else 1)  # one line of the step's log, but for `exec`
    assert collector.worked is worked
