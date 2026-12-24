"""`fact-harness claude-code` end to end against a fake `claude`: the protocol's files, the raw stream, cancel."""

import asyncio
import json
import signal
import sys
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import (
    EVENTS_ENV,
    REQUEST_ENV,
    RESULT_ENV,
    HarnessRequest,
    HarnessResult,
    SessionEvent,
    parse_event,
)
from fact.harness import cli, process
from fact.harness.claude_code import adapter
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.claude_code.sessions import project_folder
from fact.harness.protocol_io import Events
from fact.harness.stopping import listening, stopped_result
from pydantic import BaseModel

FIXTURES = Path(__file__).parent / "fixtures"
OK_STREAM = FIXTURES / "claude_stream_ok.jsonl"
PARTIAL_STREAM = FIXTURES / "claude_stream_partial.jsonl"  # partial messages: a reply, then the structured answer
FAKE = [sys.executable, str(FIXTURES / "fake_claude.py")]
SESSION = "80ea6d1c-fe93-46a2-866a-e0872757af8d"  # the session id of claude_stream_ok.jsonl


class _Watched(Events):
    """The events file, setting `session_known` once the session event is written."""

    def __init__(self, path: Path, session_known: asyncio.Event) -> None:
        super().__init__(path.open("a", encoding="utf-8", newline="\n"))
        self._session_known = session_known

    def write(self, event: BaseModel) -> None:
        super().write(event)
        if isinstance(event, SessionEvent):
            self._session_known.set()


class Run:
    """One session in `tmp_path/ws`, its events in `tmp_path/events.jsonl`."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.cwd = tmp_path / "ws"
        self.cwd.mkdir()
        self.events_path = tmp_path / "events.jsonl"
        self.record = tmp_path / "record.json"
        self.monkeypatch = monkeypatch
        self.session_known = asyncio.Event()  # set once the session's id is written to the events
        monkeypatch.setenv("FAKE_STREAM", str(OK_STREAM))
        monkeypatch.setenv("FAKE_RECORD", str(self.record))

    async def __call__(self, request: HarnessRequest) -> HarnessResult:
        events = _Watched(self.events_path, self.session_known)
        try:
            return await run_claude_code(request, events, FAKE, self.cwd)
        finally:
            events.close()

    def events(self) -> list[Any]:
        return [parse_event(line) for line in self.events_path.read_text(encoding="utf-8").splitlines()]

    def recorded(self) -> dict[str, Any]:
        return json.loads(self.record.read_text(encoding="utf-8"))


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    return Run(tmp_path, monkeypatch)


async def test_a_session_prints_the_raw_stream_writes_events_and_names_its_session_file(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")  # a worker started from a Claude Code session
    monkeypatch.setenv("FAKE_STDERR", "noise on stderr\n")
    config = run.cwd.parent / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))  # this machine's own config dir
    prompt = "reply with OK\n" + "x" * 50_000  # longer than a Windows command line

    result = await run(HarnessRequest(prompt=prompt, model="haiku", max_turns=2))

    assert (result.end, result.final_message, result.session_id) == ("no_answer", "OK", SESSION)
    # what ran, from the recorded stream: Claude Code's `init` and the model its message names
    assert (result.harness_version, result.served_model) == ("2.1.331", "claude-haiku-5-5")
    assert capsysbinary.readouterr().out.decode() == OK_STREAM.read_text(encoding="utf-8")  # the raw transcript
    assert result.session_files == [str(config / "projects" / project_folder(str(run.cwd)) / f"{SESSION}.jsonl")]
    names = [e.event for e in run.events()]
    assert names[:2] == ["message", "session"]  # the prompt first, then the session id as soon as it is known
    assert {"message", "session", "usage", "progress"} <= set(names)
    assert run.events()[0].text == prompt
    recorded = run.recorded()
    assert recorded["prompt"] == prompt
    assert recorded["argv"][:5] == ["-p", "--output-format", "stream-json", "--include-partial-messages", "--verbose"]
    assert recorded["disable_auto_memory"] == "1"
    assert recorded["entrypoint"] is None  # never inherited: Claude Code reports its own


async def test_partial_messages_stream_as_text_deltas_and_the_reply_is_the_text_before_the_answer(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    monkeypatch.setenv("FAKE_STREAM", str(PARTIAL_STREAM))

    result = await run(HarnessRequest(prompt="plan", answer_schema={"type": "object"}))

    reply = "**Round 1**\n\n1.1 Which storage? Recommended: Postgres."
    assert (result.end, result.final_message) == ("answered", reply)  # never the "Done." after the answer
    assert result.answer == {"status": "done", "summary": "asked round 1", "plan_complete": False}
    texts = [(e.event, e.text) for e in run.events() if e.event in {"text_delta", "message"}][1:]  # past the prompt
    assert texts == [
        ("text_delta", "Let me look"),
        ("text_delta", " at the spec."),
        ("message", "Let me look at the spec."),
        ("text_delta", "**Round 1**\n\n"),
        ("text_delta", "1.1 Which storage?"),
        ("text_delta", " Recommended: Postgres."),
        ("message", reply),
        ("text_delta", "Done."),
        ("message", "Done."),
    ]
    raw = capsysbinary.readouterr().out.decode().splitlines()
    assert [json.loads(line)["type"] for line in raw] == [  # the raw transcript gets each message whole
        "system", "assistant", "assistant", "user", "assistant", "assistant", "user", "assistant", "result"
    ]  # fmt: skip


async def test_a_container_session_keeps_its_store_on_the_volume_and_resumes_from_another_workspace(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-fake")
    first = await run(HarnessRequest(prompt="go", isolation="container"))
    (saved,) = first.session_files
    assert Path(saved).is_relative_to(run.cwd / ".claude-config")
    moved = run.cwd / ".claude-config" / "projects" / "-other-workspace" / f"{SESSION}.jsonl"
    moved.parent.mkdir()
    Path(saved).rename(moved)  # noqa: ASYNC240 - restored at the path another run's workspace named

    resumed = await run(HarnessRequest(prompt="go on", isolation="container", resume_session_id=SESSION))

    assert resumed.end == "no_answer", resumed.final_message  # the fake found the session where --resume looks
    assert run.recorded()["config_dir"] == str(run.cwd / ".claude-config")


async def test_a_session_runs_in_its_clone_keeps_its_files_at_the_root_and_resumes_one_started_there(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-fake")
    clone = run.cwd / "répo one"
    clone.mkdir()
    await run(HarnessRequest(prompt="go", isolation="container"))  # started in the workspace root

    resumed = await run(
        HarnessRequest(prompt="go on", isolation="container", resume_session_id=SESSION, working_directory="répo one")
    )

    assert resumed.end == "no_answer", resumed.final_message  # the session was found where --resume looks
    assert Path(run.recorded()["cwd"]) == clone
    (saved,) = resumed.session_files
    assert Path(saved).is_relative_to(run.cwd / ".claude-config")
    assert not any(clone.iterdir())  # nothing of the harness's in the clone


@pytest.mark.parametrize("folder", ["../elsewhere", "/abs", "C:/abs", "a/../../b"])
async def test_a_working_directory_outside_the_workspace_is_refused(run: Run, folder: str) -> None:
    result = await run(HarnessRequest(prompt="go", working_directory=folder))
    assert result.end == "error"
    assert not run.record.exists()  # claude never started


async def test_a_missing_token_in_a_container_is_a_credential_error(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    result = await run(HarnessRequest(prompt="go", isolation="container"))
    assert result.end == "credential_error"
    assert "claude setup-token" in result.final_message


async def test_cancel_kills_claude(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_HANG", "1")
    task = asyncio.create_task(run(HarnessRequest(prompt="go")))
    async with asyncio.timeout(30):
        await run.session_known.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 30)  # returns only once the fake process has been killed


async def test_the_runners_signal_stops_claude_and_the_result_names_the_session_to_resume(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_HANG", "1")
    with listening():
        task = asyncio.create_task(run(HarnessRequest(prompt="go")))
        async with asyncio.timeout(30):
            await run.session_known.wait()
            signal.raise_signal(signal.SIGBREAK if sys.platform == "win32" else signal.SIGTERM)
            result = stopped_result(await task)
    assert (result.end, result.session_id) == ("interrupted", SESSION)


def test_an_answer_given_before_the_stop_took_effect_stands() -> None:
    answered = HarnessResult(end="answered", answer={"status": "done"})
    assert stopped_result(answered) == answered


async def test_a_process_that_ignores_stdin_is_an_error_not_a_crash(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SKIP_STDIN", "1")
    result = await run(HarnessRequest(prompt="x" * 4_000_000))
    assert result.end == "error"
    assert "exit code 1" in result.detail


async def test_an_overlong_line_is_dropped_and_the_stream_continues(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    longest = max(len(line.encode("utf-8")) for line in OK_STREAM.read_text(encoding="utf-8").splitlines())
    monkeypatch.setattr(process, "LINE_LIMIT", longest)
    monkeypatch.setenv("FAKE_LONG_LINE", str(longest * 3 + 1))
    result = await run(HarnessRequest(prompt="go"))
    lines = capsysbinary.readouterr().out.decode().splitlines()
    assert lines[1:] == OK_STREAM.read_text(encoding="utf-8").splitlines()  # the long line leaves only a marker
    assert lines[0] == process.DROPPED_LINE
    assert result.final_message == "OK"


def test_the_command_reads_the_request_and_writes_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    request = tmp_path / "request.json"
    request.write_text(HarnessRequest(prompt="go").model_dump_json(), encoding="utf-8")
    for name, file in ((REQUEST_ENV, request), (EVENTS_ENV, tmp_path / "e.jsonl"), (RESULT_ENV, tmp_path / "r.json")):
        monkeypatch.setenv(name, str(file))
    monkeypatch.setenv("FAKE_STREAM", str(OK_STREAM))
    monkeypatch.setattr(adapter, "_binary", lambda: FAKE)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exited:
        cli.main(["claude-code"])

    assert exited.value.code == 0
    assert HarnessResult.model_validate_json((tmp_path / "r.json").read_bytes()).session_id == SESSION
    assert capsysbinary.readouterr().out


def test_the_command_without_the_protocol_s_variables_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(REQUEST_ENV, raising=False)
    with pytest.raises(SystemExit) as exited:
        cli.main(["claude-code"])
    assert exited.value.code == 2  # noqa: PLR2004
