"""
An interactive turn through a live `claude` (`keep_alive_s`): one process across turns, `--resume` once it is gone.

And every way it ends. Against a fake `claude` that answers stream-json input; the relay is the real one.
"""

import asyncio
import json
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
    _wait_gone,
    end_all,
    end_process,
    live_dir,
    read_record,
    relay_record,
    session_record,
    write_record,
)
from fact.core.process_records import process_alive
from fact.harness.claude_code import live_process as live_module
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.protocol_io import Events
from fact.harness.stopping import listening, request_stop, stopped_result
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
        self,
        prompt: str,
        *,
        resume: str | None = SESSION,
        keep_alive_s: float = 60,
        events: Events | None = None,
        working_directory: str | None = None,
    ) -> HarnessResult:
        request = HarnessRequest(
            prompt=prompt,
            answer_schema=SCHEMA,
            resume_session_id=resume,
            keep_alive_s=keep_alive_s,
            working_directory=working_directory,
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


def _relay(live: Live) -> psutil.Process:
    """Return the live relay's process, taken while it runs: its pid alone may name another process later."""
    return psutil.Process(live.record().pid)


async def _wait_end(relay: psutil.Process) -> None:
    """
    Wait for the relay's process to end, never sampling its port.

    The relay removes its records and closes its listener, then kills itself: the asking side sees its connection
    close, and Windows releases the process a little later. Not `psutil.wait_procs`: on a loaded Linux its
    `pidfd_open` failed with `EINVAL` on a relay that was ending.
    """
    await asyncio.to_thread(_wait_gone, relay)


async def _ended(live: Live, relay: psutil.Process) -> bool:
    """Whether the relay ended, waited for, and left no record."""
    await _wait_end(relay)
    return not process_alive(relay) and not any(live_dir(live.cwd).glob("*.json"))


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
    relay = _relay(live)
    bystander = subprocess.Popen(  # noqa: ASYNC220 - killed below, never waited on while it runs
        [sys.executable, "-c", "input()"], stdin=subprocess.PIPE, start_new_session=True
    )
    try:
        if gone == "died uncleanly, its pid reused":  # a reboot, the OOM killer, a container restarted
            end_process(record.pid)
            await _wait_end(relay)
            # the records outlive it, naming a pid that is now another process's
            stale = record.model_copy(update={"pid": bystander.pid})
            write_record(session_record(live.cwd, SESSION), stale)
            write_record(relay_record(live.cwd, bystander.pid), stale.model_copy(update={"session_id": None}))
        else:  # a workspace without it: another runner, a restored draft
            session_record(live.cwd, SESSION).unlink()
            relay_record(live.cwd, record.pid).unlink()  # last: the relay sees it gone, and removes its session's too

        result = await live.turn("split it")

        assert bystander.poll() is None  # nothing but the relay that holds the record's token is ended
    finally:
        bystander.kill()
        bystander.communicate(timeout=EXIT_TIMEOUT_S)  # its end, and its stdin closed
    _, second = live.starts()  # a second process: its pid may be the first one's, reused
    assert second["argv"][second["argv"].index("--resume") + 1] == SESSION
    assert (result.end, result.session_id, result.answer) == ("answered", SESSION, {"turn": 1})
    assert live.record().token != record.token  # the new one is live for the turn after
    assert result.live_reused is False  # a cold resume


async def test_a_live_claude_ends_after_its_keep_alive_without_a_turn(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    relay = _relay(live)  # before the short keep-alive, which may be over as soon as its turn returns
    await live.turn("split it", keep_alive_s=0.05)

    assert await _ended(live, relay)


async def test_a_turn_canceled_mid_way_ends_its_live_claude(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    relay = _relay(live)
    events = _Reached(live.events_path)
    turn = asyncio.create_task(live.turn("hang on this", events=events))
    await asyncio.wait_for(events.reached.wait(), EXIT_TIMEOUT_S)  # claude has the message, and never answers it

    turn.cancel()  # a stop, a worker shutdown, a timeout
    with pytest.raises(asyncio.CancelledError):
        await turn

    assert await _ended(live, relay)


async def test_a_turn_stopped_at_its_limit_ends_its_live_claude_and_names_the_session(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    relay = _relay(live)
    events = _Reached(live.events_path)
    with listening():
        turn = asyncio.create_task(live.turn("hang on this", events=events))
        await asyncio.wait_for(events.reached.wait(), EXIT_TIMEOUT_S)
        request_stop()
        result = stopped_result(await asyncio.wait_for(turn, EXIT_TIMEOUT_S))

    assert (result.end, result.session_id) == ("interrupted", SESSION)
    assert await _ended(live, relay)


async def test_teardown_stops_every_live_claude_of_the_workspace(live: Live) -> None:
    await live.turn("plan the widget", resume=None)
    record = live.record()
    relay = _relay(live)

    assert end_all(live.cwd) == [record.pid]

    assert not process_alive(relay)  # the stop waited for the relay to end
    assert not any(live_dir(live.cwd).glob("*.json"))


async def test_a_turn_of_another_launch_stops_the_live_claude_and_resumes(
    live: Live, monkeypatch: pytest.MonkeyPatch
) -> None:
    await live.turn("plan the widget", resume=None)
    relay = _relay(live)
    monkeypatch.setenv("FACT_OTHER_LAUNCH", "1")  # another environment: another fingerprint

    result = await live.turn("split it")

    assert not process_alive(relay)  # stopped before the new one started
    assert (result.end, result.answer) == ("answered", {"turn": 1})
    assert "--resume" in live.starts()[1]["argv"]


async def test_a_session_started_at_the_root_resumes_in_a_new_claude_in_the_clone(live: Live) -> None:
    clone = live.cwd / "répo one"
    clone.mkdir()
    await live.turn("plan the widget", resume=None)  # a live claude in the workspace root, from before
    relay = _relay(live)

    result = await live.turn("split it", working_directory="répo one")

    assert not process_alive(relay)  # the root's claude does not take a turn meant for the clone
    first, second = live.starts()
    assert (Path(first["cwd"]), Path(second["cwd"])) == (live.cwd, clone)
    assert second["argv"][second["argv"].index("--resume") + 1] == SESSION
    assert (result.end, result.answer) == ("answered", {"turn": 1})
    assert read_record(session_record(live.cwd, SESSION)) is not None  # its records stay at the root
    assert not any(clone.iterdir())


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
