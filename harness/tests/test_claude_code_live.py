"""
An interactive turn through a live `claude` (`keep_alive_s`): one process across turns, `--resume` once it is gone.

And every way it ends. Against a fake `claude` that answers stream-json input; the relay is the real one.
"""

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psutil
import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult, SessionEvent
from fact.core.live_sessions import (
    LiveRecord,
    end_all,
    end_process,
    live_dir,
    read_record,
    relay_record,
    session_record,
    write_record,
)
from fact.harness.claude_code import live as live_module
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.protocol_io import Events
from pydantic import BaseModel

FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_live_claude.py")]
SESSION = "5f0c0b8e-6a5e-4d0e-9a51-2f6f0f5b7a10"
TURN_API_MS = 100  # the fake's `duration_api_ms` per turn
SCHEMA = {"type": "object", "properties": {"turn": {"type": "integer"}}}
EXIT_TIMEOUT_S = 10.0


class _Reached(Events):
    """Events that set `reached` once the turn's message reached `claude` (its echo names the session)."""

    def __init__(self, path: Path) -> None:
        super().__init__(path.open("a", encoding="utf-8", newline="\n"))
        self.reached = asyncio.Event()

    def write(self, event: BaseModel) -> None:
        super().write(event)
        if isinstance(event, SessionEvent):
            self.reached.set()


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

    async def turn(
        self, prompt: str, *, resume: str | None = SESSION, keep_alive_s: float = 60, events: Events | None = None
    ) -> HarnessResult:
        request = HarnessRequest(
            prompt=prompt, answer_schema=SCHEMA, resume_session_id=resume, keep_alive_s=keep_alive_s
        )
        events = events or Events(self.events_path.open("a", encoding="utf-8", newline="\n"))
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
    monkeypatch.setattr(live_module, "WATCH_INTERVAL_S", 0.05)  # the relay's own checks, not a wait of the test's
    session = Live(tmp_path, monkeypatch)
    yield session
    end_all(session.cwd)


def _reachable(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


async def _watch(port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open a connection to the relay that says nothing: it closes when the relay exits."""
    return await asyncio.open_connection("127.0.0.1", port)


async def _exited(watch: tuple[asyncio.StreamReader, asyncio.StreamWriter]) -> None:
    reader, writer = watch
    with contextlib.suppress(ConnectionResetError):
        await asyncio.wait_for(reader.read(), EXIT_TIMEOUT_S)
    writer.close()


def _exited_process(pid: int) -> None:
    """
    Wait for the relay `pid` to end, which closes its listening socket.

    Its connections can close first: Windows resets them while it still tears the process down, the port answering.
    """
    with contextlib.suppress(psutil.NoSuchProcess):
        process = psutil.Process(pid)
        try:
            process.wait(EXIT_TIMEOUT_S)
        except psutil.TimeoutExpired:  # a POSIX relay is not ours to reap: dead, it is a zombie until its parent does
            assert process.status() == psutil.STATUS_ZOMBIE


def _gone(record: LiveRecord) -> bool:
    _exited_process(record.pid)
    return not _reachable(record.port)


def _ended(live: Live, record: LiveRecord) -> bool:
    return _gone(record) and not any(live_dir(live.cwd).glob("*.json"))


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
    assert (first.live_reused, second.live_reused) == (False, True)  # a cold start, then a warm turn
    # its `init` comes before the turn's echo, yet is read
    assert (second.harness_version, second.served_model) == ("2.1.331", "claude-opus-5-5")
    assert second.session_files
    assert Path(second.session_files[0]).is_file()  # noqa: ASYNC240 - one stat


@pytest.mark.parametrize("gone", ["died uncleanly, its pid reused", "record removed"])
async def test_once_the_live_claude_is_gone_the_next_turn_resumes_the_saved_session(live: Live, gone: str) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()
    bystander = subprocess.Popen(  # noqa: ASYNC220 - killed below, never waited on while it runs
        [sys.executable, "-c", "input()"], stdin=subprocess.PIPE, start_new_session=True
    )
    try:
        if gone == "died uncleanly, its pid reused":  # a reboot, the OOM killer, a container restarted
            watch = await _watch(record.port)
            end_process(record.pid)
            await _exited(watch)
            # the records outlive it, naming a pid that is now another process's
            stale = record.model_copy(update={"pid": bystander.pid})
            write_record(session_record(live.cwd, SESSION), stale)
            write_record(relay_record(live.cwd, bystander.pid), stale.model_copy(update={"session_id": None}))
        else:  # a workspace without it: another runner, a restored draft
            relay_record(live.cwd, record.pid).unlink()
            session_record(live.cwd, SESSION).unlink()

        result = await live.turn("split it")

        assert bystander.poll() is None  # nothing but the relay that holds the record's token is ended
    finally:
        bystander.kill()
        bystander.wait()
    first, second = live.starts()
    assert second["argv"][second["argv"].index("--resume") + 1] == SESSION
    assert second["pid"] != first["pid"]
    assert (result.end, result.session_id, result.answer) == ("answered", SESSION, {"turn": 1})
    assert live.record().pid != record.pid  # the new one is live for the turn after
    assert result.live_reused is False  # a cold resume


async def test_a_live_claude_ends_after_its_keep_alive_without_a_turn(live: Live) -> None:
    await live.turn("plan the widget", resume=None, keep_alive_s=0.05)
    record = live.record()
    watch = await _watch(record.port)

    await _exited(watch)

    assert _ended(live, record)


async def test_a_turn_canceled_mid_way_ends_its_live_claude(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()
    watch = await _watch(record.port)
    events = _Reached(live.events_path)
    turn = asyncio.create_task(live.turn("hang on this", events=events))
    await asyncio.wait_for(events.reached.wait(), EXIT_TIMEOUT_S)  # claude has the message, and never answers it

    turn.cancel()  # a stop, a worker shutdown, a timeout
    with pytest.raises(asyncio.CancelledError):
        await turn

    await _exited(watch)
    assert _ended(live, record)


async def test_teardown_stops_every_live_claude_of_the_workspace(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()

    assert end_all(live.cwd) == [record.pid]

    assert _ended(live, record)  # the stop waited for the relay to end


async def test_a_turn_of_another_launch_stops_the_live_claude_and_resumes(
    live: Live, monkeypatch: pytest.MonkeyPatch
) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()
    monkeypatch.setenv("FACT_OTHER_LAUNCH", "1")  # another environment: another fingerprint

    result = await live.turn("split it")

    assert _gone(record)  # stopped before the new one started
    assert (result.end, result.answer) == ("answered", {"turn": 1})
    assert "--resume" in live.starts()[1]["argv"]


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
    assert result.live_reused is None  # no live process kept
    assert not live_dir(live.cwd).exists()
