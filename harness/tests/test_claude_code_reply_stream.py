"""An answer's `reply` streamed as it is written: decoded from the `StructuredOutput` call's partial JSON."""

import json
from typing import Any

import pytest
from fact.core.harness_protocol import TextDeltaEvent, ToolCallEvent
from fact.harness.claude_code.collector import Collector
from fact.harness.claude_code.events import EventTranslator
from fact.harness.claude_code.reply_stream import ReplyStream

REPLY = 'Round 1 \u00e9t\u00e9 \U0001f680 "quoted" \\ back\n1.1 Which store?\tPostgres. {not json} \ud83d'
ANSWER = {
    "reply": REPLY,
    "output": {"reply": "nested, never shown", "tasks": ["a", "b"]},
    "status": "done",
    "summary": 'a "reply": here',
}


@pytest.mark.parametrize("ensure_ascii", [True, False])
def test_every_split_of_the_answer_streams_exactly_its_decoded_reply(ensure_ascii: bool) -> None:  # noqa: FBT001
    text = json.dumps(ANSWER, ensure_ascii=ensure_ascii)  # escapes and surrogate pairs, \ud83d\ude80, in the JSON
    expected = REPLY.replace("\ud83d", "\ufffd")  # the lone high surrogate cannot be written as UTF-8
    for cut in range(len(text) + 1):
        stream = ReplyStream()
        assert stream.feed(text[:cut]) + stream.feed(text[cut:]) == expected, cut
    stream = ReplyStream()
    assert "".join(stream.feed(char) for char in text) == expected


def test_an_answer_whose_reply_comes_after_other_fields_streams_only_the_reply() -> None:
    text = json.dumps({"output": {"tasks": [{"x": "y"}]}, "summary": "s", "reply": "Hi."})
    assert ReplyStream().feed(text) == "Hi."


def _partial(event: dict[str, Any], parent: str | None = None) -> dict[str, Any]:
    return {"type": "stream_event", "event": event, "session_id": "s", "parent_tool_use_id": parent}


def _tool(index: int, name: str, pieces: list[str], parent: str | None = None) -> list[dict[str, Any]]:
    start = {"type": "content_block_start", "index": index, "content_block": {"type": "tool_use", "name": name}}
    return [
        _partial(start, parent),
        *(
            _partial(
                {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {"type": "input_json_delta", "partial_json": p},
                },
                parent,
            )
            for p in pieces
        ),
        _partial({"type": "content_block_stop", "index": index}, parent),
    ]


def test_a_turn_given_as_a_progress_update_streams_its_answers_reply_as_text_deltas() -> None:
    text = json.dumps({"reply": "**Round 1**\n\n1.1 Which store? \\o/", "status": "done", "summary": "asked"})
    pieces = [text[:5], text[5:14], text[14:30], text[30:]]  # `\n` and `\\` split between pieces
    answer = json.loads(text)
    messages = [
        _partial({"type": "message_start", "message": {"content": []}}),
        {  # the text before the call, returned as a summarized progress update: no `text` block
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {"content": [{"type": "thinking", "thinking": "Asking round 1.", "signature": "x"}]},
        },
        *_tool(0, "Read", ['{"file_path": "reply.md"}']),
        *_tool(0, "StructuredOutput", ['{"reply": "a subagent\'s"}'], parent="toolu_task"),
        *_tool(1, "StructuredOutput", pieces),
        {
            "type": "assistant",
            "parent_tool_use_id": None,
            "message": {"content": [{"type": "tool_use", "id": "t", "name": "StructuredOutput", "input": answer}]},
        },
    ]
    collector = Collector()
    translator = EventTranslator(collector)
    events = []
    for message in messages:
        collector.add(message)
        events += translator.events(message)

    deltas = [e.text for e in events if isinstance(e, TextDeltaEvent)]
    assert "".join(deltas) == answer["reply"]
    assert len(deltas) > 1  # as it is written, not at once
    assert [e.input for e in events if isinstance(e, ToolCallEvent)] == [answer]  # the reply is in the answer
    assert collector.reply == ""  # no text: the turn's reply is the answer's `reply` (`fact.sdk.interactive_turns`)
