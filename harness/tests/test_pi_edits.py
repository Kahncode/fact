"""
`fact-harness pi`: Pi's `edit` and `write` calls from a `pi --mode json` stream (`pi_stream_edit.jsonl`).

The events they become are the web UI's fixture of a Pi session's edits (`web/src/test/pi-edit-events.jsonl`), which
its transcript shows as diffs: this test keeps the two the same.
"""

from pathlib import Path

from fact.core.harness_protocol import event_line
from fact.harness.pi.stream import Stream, parse_line

# Pi's event shapes as `AgentSessionEvent` (`pi-coding-agent`'s `core/agent-session.d.ts`) declares them, its tools'
# arguments as `core/tools/edit.ts` (`path`, `edits` of `oldText` and `newText`) and `core/tools/write.ts` declare them
EDIT_STREAM = Path(__file__).parent / "fixtures" / "pi_stream_edit.jsonl"
WEB_EVENTS = Path(__file__).parents[2] / "web" / "src" / "test" / "pi-edit-events.jsonl"


def test_an_edit_and_a_write_are_tool_calls_with_pi_s_arguments_as_the_web_fixture_holds_them() -> None:
    stream = Stream()
    lines = EDIT_STREAM.read_text(encoding="utf-8").splitlines()
    events = [e for line in lines if (event := parse_line(line)) is not None for e in stream.events(event)]

    written = [event_line(e) for e in events]
    assert written == WEB_EVENTS.read_text(encoding="utf-8").splitlines()
