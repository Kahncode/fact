"""
An interactive turn through a live `claude` (`keep_alive_s`): one process across turns, `--resume` once it is gone.

And every way it ends. Against a fake `claude` that answers stream-json input; the relay is the real one.
"""

import asyncio
import json
import socket
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult
from fact.core.live_sessions import (
    LiveRecord,
    end_all,
    end_process,
    live_dir,
    read_record,
    relay_record,
    session_record,
)
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.protocol_io import Events

FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_live_claude.py")]
SESSION = "5f0c0b8e-6a5e-4d0e-9a51-2f6f0f5b7a10"
TURN_API_MS = 100  # the fake's `duration_api_ms` per turn
SCHEMA = {"type": "object", "properties": {"turn": {"type": "integer"}}}


class Live:
    """Turns of one session in `tmp_path/ws`; every `claude` start is a line of `tmp_path/starts.jsonl`."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.cwd = tmp_path / "ws"
        self.cwd.mkdir()
        self.events_path = tmp_path / "events.jsonl"
        self.starts_path = tmp_path / "starts.jsonl"
        monkeypatch.setenv("FAKE_STARTS", str(self.starts_path))
        monkeypatch.setenv("FAKE_SESSION", SESSION)
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))

    async def turn(self, prompt: str, *, resume: str | None = SESSION, keep_alive_s: float = 60) -> HarnessResult:
        request = HarnessRequest(
            prompt=prompt, answer_schema=SCHEMA, resume_session_id=resume, keep_alive_s=keep_alive_s
        )
        events = Events(self.events_path.open("a", encoding="utf-8", newline="\n"))
        try:
            return await run_claude_code(request, events, FAKE, self.cwd)
        finally:
            events.close()

    def starts(self) -> list[dict[str, Any]]:
        if not self.starts_path.exists():
            return []
        return [json.loads(line) for line in self.starts_path.read_text(encoding="utf-8").splitlines()]

    def record(self) -> LiveRecord:
        found = read_record(session_record(self.cwd, SESSION))
        assert found is not None
        return found


@pytest.fixture
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Live]:
    session = Live(tmp_path, monkeypatch)
    yield session
    end_all(session.cwd)


def _reachable(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


async def _until(condition: Callable[[], bool], timeout: float = 20) -> None:  # noqa: ASYNC109 - a test's bound
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.1)


def _ended(live: Live, port: int) -> bool:
    return not any(live_dir(live.cwd).glob("*.json")) and not _reachable(port)


async def test_a_second_turn_is_answered_by_the_claude_the_first_turn_started(live: Live) -> None:
    first = await live.turn("plan the widget", resume=None)
    second = await live.turn("split it")

    assert len(live.starts()) == 1  # no new claude for the second turn
    assert "--resume" not in live.starts()[0]["argv"]
    assert {"--input-format", "stream-json", "--replay-user-messages"} <= set(live.starts()[0]["argv"])
    assert (first.end, first.session_id, first.answer) == ("answered", SESSION, {"turn": 1})
    assert (second.end, second.session_id, second.answer) == ("answered", SESSION, {"turn": 2})
    assert second.final_message == "reply 2 to split it"
    assert second.model_time_ms == TURN_API_MS  # the turn's own, not the process's running total
    assert second.session_files
    assert Path(second.session_files[0]).is_file()  # noqa: ASYNC240 - one stat


@pytest.mark.parametrize("gone", ["killed", "record removed"])
async def test_once_the_live_claude_is_gone_the_next_turn_resumes_the_saved_session(live: Live, gone: str) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()
    if gone == "killed":  # a worker restart on `local` keeps it; a crash does not
        end_process(record.pid)
    else:  # a workspace without it: another runner, a restored draft
        relay_record(live.cwd, record.pid).unlink()
        session_record(live.cwd, SESSION).unlink()
    await _until(lambda: not _reachable(record.port))

    result = await live.turn("split it")

    first, second = live.starts()
    assert second["argv"][second["argv"].index("--resume") + 1] == SESSION
    assert second["pid"] != first["pid"]
    assert (result.end, result.session_id, result.answer) == ("answered", SESSION, {"turn": 1})
    assert live.record().pid != record.pid  # the new one is live for the turn after


async def test_a_live_claude_ends_after_its_keep_alive_without_a_turn(live: Live) -> None:
    await live.turn("plan the widget", resume=None, keep_alive_s=0.5)
    port = live.record().port

    await _until(lambda: _ended(live, port))


async def test_a_turn_canceled_mid_way_ends_its_live_claude(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    port = live.record().port
    turn = asyncio.create_task(live.turn("hang on this"))
    await _until(lambda: "hang on this" in live.events_path.read_text(encoding="utf-8"))
    await asyncio.sleep(0.5)  # the message reached the relay

    turn.cancel()  # a stop, a worker shutdown, a timeout
    with pytest.raises(asyncio.CancelledError):
        await turn

    await _until(lambda: _ended(live, port))


async def test_teardown_ends_every_live_claude_of_the_workspace(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()

    assert end_all(live.cwd) == [record.pid]

    await _until(lambda: not _reachable(record.port))
    assert not any(live_dir(live.cwd).glob("*.json"))


async def test_a_turn_without_keep_alive_runs_a_batch_claude_and_leaves_nothing_alive(live: Live) -> None:
    stream = Path(__file__).parent / "fixtures" / "claude_stream_ok.jsonl"
    request = HarnessRequest(prompt="hi")
    events = Events(live.events_path.open("a", encoding="utf-8", newline="\n"))
    fake = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_claude.py")]
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("FAKE_STREAM", str(stream))
        try:
            result = await run_claude_code(request, events, fake, live.cwd)
        finally:
            events.close()

    assert (result.end, result.session_id) == ("no_answer", "80ea6d1c-fe93-46a2-866a-e0872757af8d")
    assert not live_dir(live.cwd).exists()
