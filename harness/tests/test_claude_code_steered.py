"""A batch session that takes a person's instructions while it runs (`FACT_HARNESS_STEERING`), against a fake `claude`."""

import json
import sys
from pathlib import Path

import pytest
from fact.core.harness_protocol import (
    STEERING_ENV,
    HarnessRequest,
    MessageEvent,
    SteeringMessage,
    parse_event,
)
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.protocol_io import Events

FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_steered_claude.py")]
SCHEMA = {"type": "object", "properties": {"heard": {"type": "array"}}}


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FAKE_ARGV", str(tmp_path / "argv.json"))
    monkeypatch.setenv(STEERING_ENV, str(tmp_path / "steering.jsonl"))
    (tmp_path / "ws").mkdir()
    return tmp_path


async def _run(tmp_path: Path) -> tuple[dict, list]:
    events_path = tmp_path / "events.jsonl"
    events = Events(events_path.open("a", encoding="utf-8", newline="\n"))
    try:
        result = await run_claude_code(
            HarnessRequest(prompt="implement it", answer_schema=SCHEMA), events, FAKE, tmp_path / "ws"
        )
    finally:
        events.close()
    parsed = [parse_event(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
    return result.model_dump(), parsed


def _steer(tmp_path: Path, *messages: SteeringMessage) -> None:
    with (tmp_path / "steering.jsonl").open("a", encoding="utf-8") as f:
        for message in messages:
            f.write(message.model_dump_json() + "\n")


async def test_an_instruction_reaches_the_running_turn_and_is_acknowledged(
    ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_TAKES", "1")
    _steer(ws, SteeringMessage(id="i1", text="## Additional instructions\n\nuse the fixture"))
    result, events = await _run(ws)

    assert result["end"] == "answered"
    assert result["answer"] == {"heard": ["## Additional instructions\n\nuse the fixture"]}  # in the same session
    argv = json.loads((ws / "argv.json").read_text(encoding="utf-8"))
    assert argv[:4] == ["-p", "--input-format", "stream-json", "--replay-user-messages"]
    delivered = [e for e in events if isinstance(e, MessageEvent) and e.steering_id]
    assert [(e.role, e.steering_id, e.text) for e in delivered] == [
        ("user", "i1", "## Additional instructions\n\nuse the fixture")
    ]


async def test_with_no_instruction_the_session_ends_at_its_result(ws: Path) -> None:
    result, events = await _run(ws)

    assert result["end"] == "answered"
    assert result["answer"] == {"heard": []}
    assert not [e for e in events if isinstance(e, MessageEvent) and e.steering_id]
