"""`fact-harness pi`: the session's notices from a `pi --mode json` stream (`pi_stream_notices.jsonl`)."""

from pathlib import Path

from fact.core.harness_protocol import NoticeEvent, ProgressEvent
from fact.harness.pi.stream import Stream, parse_line

# Pi's event shapes as `AgentSessionEvent` (`pi-coding-agent`'s `core/agent-session.d.ts`) declares them
NOTICES_STREAM = Path(__file__).parent / "fixtures" / "pi_stream_notices.jsonl"


def test_a_retry_and_a_compaction_are_notices_beside_their_progress_lines_and_an_unknown_type_one_notice() -> None:
    stream = Stream()
    lines = NOTICES_STREAM.read_text(encoding="utf-8").splitlines()
    events = [e for line in lines if (event := parse_line(line)) is not None for e in stream.events(event)]

    notices = [(e.notice_type, e.severity, e.text, e.native_type) for e in events if isinstance(e, NoticeEvent)]
    assert notices == [
        (
            "api_retry",
            "warning",
            "Rate limited · retrying in 2 s (attempt 1 of 3): 429 Too Many Requests: rate limit exceeded",
            None,
        ),
        ("compaction", "info", "Context compacting (threshold)", None),
        ("unknown", "info", "Not understood yet: thinking_level_changed", "thinking_level_changed"),
    ]
    assert [e.text for e in events if isinstance(e, ProgressEvent)] == [
        "Pi retries the model call (attempt 1): 429 Too Many Requests: rate limit exceeded",
        "Pi compacts the session's context (threshold)",
        "warning harness_unknown_message: Pi sent thinking_level_changed, which fact does not translate yet",
    ]
