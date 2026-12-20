"""
A chat's live `claude` prepared ahead of its first turn (`HarnessRequest.prepare`), and taken by that turn.

The prepared process has no instructions or answer schema on its command line: the first turn gives them in Claude
Code's `initialize` request. Against the fake `claude` of the live tests; the relay is the real one.
"""

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult
from fact.core.live_sessions import end_all, prepared_record
from fact.harness.claude_code import live_process
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.protocol_io import Events

FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_live_claude.py")]
SESSION = "5f0c0b8e-6a5e-4d0e-9a51-2f6f0f5b7a10"
SCHEMA = {"type": "object", "properties": {"turn": {"type": "integer"}}}


class Chat:
    """A chat's workspace in `tmp_path/ws é`; each `claude` start and `initialize` is a line of its file."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = tmp_path / "ws é"
        self.root.mkdir()
        self.starts_path, self.inits_path = tmp_path / "starts.jsonl", tmp_path / "inits.jsonl"
        monkeypatch.setenv("FAKE_STARTS", str(self.starts_path))
        monkeypatch.setenv("FAKE_INITS", str(self.inits_path))
        monkeypatch.setenv("FAKE_SESSION", SESSION)
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
        self.events = tmp_path / "events.jsonl"

    async def run(self, request: HarnessRequest) -> HarnessResult:
        events = Events(self.events.open("a", encoding="utf-8", newline="\n"))
        try:
            return await run_claude_code(request, events, FAKE, self.root)
        finally:
            events.close()

    @staticmethod
    def lines(path: Path) -> list[dict[str, Any]]:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        return [json.loads(line) for line in text.splitlines()]


def _request(prompt: str = "", *, model: str = "opus", prepare: bool = False) -> HarnessRequest:
    return HarnessRequest(
        prompt=prompt,
        answer_schema=None if prepare else SCHEMA,
        instructions=None if prepare else "You plan.",
        model=model,
        keep_alive_s=60,
        prepare=prepare,
    )


@pytest.fixture
def chat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Chat]:
    monkeypatch.setattr(live_process, "WATCH_INTERVAL_S", 0.05)  # the relay's own checks, not a wait of the test's
    found = Chat(tmp_path, monkeypatch)
    yield found
    end_all(found.root)


async def test_the_first_turn_takes_the_prepared_claude_and_initializes_it(chat: Chat) -> None:
    prepared = await chat.run(_request(prepare=True))
    assert prepared.end == "answered"
    assert prepared_record(chat.root).is_file()
    assert chat.lines(chat.inits_path) == []  # nothing sent before the turn

    first = await chat.run(_request("plan the widget"))

    (start,) = chat.lines(chat.starts_path)  # no claude started for the turn
    assert {"--json-schema", "--append-system-prompt-file"}.isdisjoint(start["argv"])
    (init,) = chat.lines(chat.inits_path)
    assert init["request"] == {"subtype": "initialize", "appendSystemPrompt": "You plan.", "jsonSchema": SCHEMA}
    assert (first.end, first.answer, first.live_reused, first.live_prepared) == ("answered", {"turn": 1}, True, True)
    assert not prepared_record(chat.root).exists()  # a prepared process takes one turn


async def test_a_turn_of_another_launch_stops_the_prepared_claude_and_starts_its_own(chat: Chat) -> None:
    await chat.run(_request(prepare=True, model="opus"))

    first = await chat.run(_request("plan the widget", model="sonnet"))  # another pick in the composer

    own = chat.lines(chat.starts_path)[-1]  # the prepared one may be stopped before it wrote its line
    assert own["argv"][own["argv"].index("--model") + 1] == "sonnet"
    assert (first.end, first.live_reused, first.live_prepared) == ("answered", False, False)
    assert [i["pid"] for i in chat.lines(chat.inits_path)] == [own["pid"]]  # the prepared one never initialized
    assert not prepared_record(chat.root).exists()
