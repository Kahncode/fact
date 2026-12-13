"""`fact-harness codex`: the session's notices from recorded `codex exec --json` streams."""

from pathlib import Path
from typing import Any

from fact.core.harness_protocol import NoticeEvent, ProgressEvent
from fact.harness.codex.stream import EventTranslator, parse_line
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
