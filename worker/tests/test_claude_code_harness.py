"""ClaudeCodeHarness: parsing recorded stream-json fixtures, argv, and running a fake `claude` end to end."""

import asyncio
import json
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.harnesses import ClaudeCodeHarness, HarnessError, HarnessRequest, PermissionDenial
from fact.worker.harnesses.claude_code import parse_line, result_from_messages
from fact.worker.runners import LocalRunner, RunnerCapabilities, process

FIXTURES = Path(__file__).parent / "fixtures"
OK_STREAM = FIXTURES / "claude_stream_ok.jsonl"
ERROR_STREAM = FIXTURES / "claude_stream_error.jsonl"
REJECTED_STREAM = FIXTURES / "claude_stream_rejected.jsonl"
LIMIT_ERROR_STREAM = FIXTURES / "claude_stream_limit_error.jsonl"
FAKE = [sys.executable, str(FIXTURES / "fake_claude.py")]
OAUTH = "sk-ant-oat01-fake"
LOCAL = LocalRunner(Settings())


class ContainerRunner:
    """Only what the harness asks a container runner before it runs anything."""

    task_queue = "sandbox"

    def capabilities(self) -> RunnerCapabilities:
        return RunnerCapabilities(name="docker", isolation="container", runs_as_user=False)


def _ws(root: Path | str) -> WorkspaceHandle:
    return WorkspaceHandle(run_id="r1", root=str(root), task_queue="sandbox")


def _local(command: list[str] | None = None) -> ClaudeCodeHarness:
    return ClaudeCodeHarness(LOCAL, command)


def _container() -> ClaudeCodeHarness:
    return ClaudeCodeHarness(ContainerRunner(), oauth_token=OAUTH)  # type: ignore[arg-type]


# values read from the recorded fixtures
OK_TOKENS_OUT = 4
ERROR_TURNS = 2
ERROR_TOKENS_OUT = 395


def _messages(path: Path) -> list[dict[str, Any]]:
    return [m for line in path.read_text(encoding="utf-8").splitlines() if (m := parse_line(line)) is not None]


def test_ok_fixture_parses_into_result() -> None:
    result = result_from_messages(_messages(OK_STREAM), exit_code=0)
    assert result.final_message == "OK"
    assert result.is_error is False
    assert result.usage.tokens_in == 2 + 19489 + 13121
    assert result.usage.tokens_out == OK_TOKENS_OUT
    assert result.usage.cost_usd == pytest.approx(0.00403121)
    assert (result.usage.cache_write_tokens, result.usage.cache_read_tokens) == (19489, 13121)
    assert result.usage.partial is False


def test_max_turns_fixture_is_an_error() -> None:
    result = result_from_messages(_messages(ERROR_STREAM), exit_code=1)
    assert result.is_error is True
    assert result.stop_reason == "error_max_turns"
    assert result.num_turns == ERROR_TURNS
    assert "Reached maximum number of turns" in result.final_message
    assert result.usage.cost_usd == pytest.approx(0.00427571)
    assert result.usage.tokens_out == ERROR_TOKENS_OUT


def test_nonzero_exit_is_an_error_even_with_success_result() -> None:
    assert result_from_messages(_messages(OK_STREAM), exit_code=2).is_error is True


def test_missing_result_reports_stderr_and_session() -> None:
    init = _messages(OK_STREAM)[0]
    result = result_from_messages([init], exit_code=1, stderr="Error: not logged in\n")
    assert result.is_error is True
    assert result.stop_reason == "no_result"
    assert result.session_id == init["session_id"]
    assert result.final_message == "Error: not logged in"
    assert result.usage.cost_usd is None  # no result message: Claude Code reported no cost
    assert result.usage.partial is False  # only `init` arrived: the session never ran, nothing was cut short


@pytest.mark.parametrize("line", ["", "not json", "[1, 2]", "Warning: something"])
def test_parse_line_skips_non_messages(line: str) -> None:
    assert parse_line(line) is None


def test_argv_has_flags_and_never_the_prompt(tmp_path: Path) -> None:
    request = HarnessRequest(
        prompt="do the thing",
        handle=_ws(tmp_path),
        model="sonnet",
        max_turns=7,
        resume_session_id="abc",
        allowed_tools=["Read", "Bash(git status:*)"],
    )
    argv = _local(["claude"]).build_argv(request)
    assert argv[:7] == ["claude", "-p", "--output-format", "stream-json", "--verbose", "--permission-prompts", "none"]
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--max-turns") + 1] == "7"
    assert argv[argv.index("--resume") + 1] == "abc"
    assert argv[argv.index("--allowedTools") :] == ["--allowedTools", "Read", "Bash(git status:*)"]
    assert "do the thing" not in argv


@pytest.mark.parametrize("harness", [_local(["claude"]), _container()], ids=["local", "container"])
def test_listed_tools_are_the_only_ones_whatever_the_mode(tmp_path: Path, harness: ClaudeCodeHarness) -> None:
    tools = ["Read", "Edit", "Bash(git:*)"]
    request = HarnessRequest(prompt="x", handle=_ws(tmp_path), allowed_tools=tools, permission_mode="auto")
    argv = harness.build_argv(request)
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"  # never bypass: a rule like `Bash(git:*)` holds
    tools_flag = argv.index("--tools")
    assert argv[tools_flag + 1 : argv.index("--disallowedTools")] == ["Read", "Edit", "Bash"]
    assert argv[argv.index("--allowedTools") + 1 :] == tools


def test_argv_passes_permission_mode_and_schema(tmp_path: Path) -> None:
    schema = {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]}
    request = HarnessRequest(prompt="x", handle=_ws(tmp_path), permission_mode="auto", output_schema=schema)
    argv = _local(["claude"]).build_argv(request)
    assert argv[argv.index("--permission-mode") + 1] == "auto"
    assert json.loads(argv[argv.index("--json-schema") + 1]) == schema


def test_argv_omits_unset_options(tmp_path: Path) -> None:
    argv = _local(["claude"]).build_argv(HarnessRequest(prompt="x", handle=_ws(tmp_path)))
    for flag in ("--model", "--max-turns", "--resume", "--tools", "--allowedTools", "--json-schema"):
        assert flag not in argv


def test_permission_mode_defaults_to_the_pool_and_bypass_needs_a_container(tmp_path: Path) -> None:
    def mode(harness: ClaudeCodeHarness, **extra: str) -> str:
        argv = harness.build_argv(HarnessRequest(prompt="x", handle=_ws(tmp_path), **extra))  # type: ignore[arg-type]
        return argv[argv.index("--permission-mode") + 1]

    assert mode(_local(["claude"])) == "auto"
    assert mode(_container()) == "bypassPermissions"
    assert mode(_container(), permission_mode="auto") == "auto"
    with pytest.raises(HarnessError, match="only the docker pool"):
        mode(_local(["claude"]), permission_mode="bypassPermissions")


def test_container_command_gets_the_oauth_token_and_a_config_dir_on_the_volume() -> None:
    request = HarnessRequest(prompt="x", handle=_ws("/workspace"), env={"EXTRA": "1"})
    harness = _container()

    assert harness.build_argv(request)[0] == "claude"  # the image's, never a host path
    assert harness.build_env(request) == {
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_OAUTH_TOKEN": OAUTH,
        "CLAUDE_CONFIG_DIR": "/workspace/.claude-config",
        "EXTRA": "1",
    }
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in _local(["claude"]).build_env(request)  # local runs use your own login
    with pytest.raises(HarnessError, match="claude setup-token"):
        ClaudeCodeHarness(ContainerRunner()).build_env(request)  # type: ignore[arg-type]


def test_result_carries_structured_output_and_denials() -> None:
    """Shaped like a real `claude -p --json-schema --permission-prompts none` result whose Write was refused."""
    answer = {"status": "blocked", "reason": "Write to probe.txt was denied"}
    result_message = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "session_id": "s-1",
        "result": json.dumps(answer),
        "structured_output": answer,
        "permission_denials": [
            {"tool_name": "Write", "tool_use_id": "toolu_1", "tool_input": {"file_path": "probe.txt", "content": "x"}},
            {"tool_use_id": "toolu_2"},  # no tool name: skipped
        ],
    }
    result = result_from_messages([result_message], exit_code=0)
    assert result.structured_output == answer
    assert result.permission_denials == [
        PermissionDenial(tool_name="Write", tool_input={"file_path": "probe.txt", "content": "x"})
    ]


def _part(subtype: str, cost: float, answer: dict[str, Any] | None = None, text: str = "") -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": subtype,
        "is_error": False,
        "session_id": "s-1",
        "num_turns": 3,
        "total_cost_usd": cost,
        "result": json.dumps(answer) if answer else text,
        "structured_output": answer,
    }


def test_a_wakeup_after_the_answer_keeps_the_latest_answer() -> None:
    """Run gh-148-1: blocked, then done, then a timer woke it and it ended in plain text."""
    blocked, done = {"status": "blocked", "summary": "tests running"}, {"status": "done", "summary": "committed"}
    parts = [_part("success", 6.5, blocked), _part("success", 7.0, done), _part("success", 7.07, text="nothing to do")]
    result = result_from_messages(parts, exit_code=0)
    assert result.structured_output == done
    assert result.final_message == json.dumps(done)
    assert result.usage.cost_usd == pytest.approx(7.07)  # the whole session, from the last part
    assert result.num_turns == sum(p["num_turns"] for p in parts)


def test_argv_disallows_self_timers(tmp_path: Path) -> None:
    argv = _local(["claude"]).build_argv(HarnessRequest(prompt="x", handle=_ws(tmp_path)))
    assert "ScheduleWakeup" in argv[argv.index("--disallowedTools") :]


def test_allowed_rate_limit_events_record_windows_without_a_limit() -> None:
    result = result_from_messages(_messages(ERROR_STREAM), exit_code=1)
    assert result.limit_refused is False  # an error, but not the usage limit
    windows = {w.name: (w.utilization, w.resets_at, w.rejected) for w in result.usage_windows.windows}
    assert windows == {
        "five_hour": (0.23, datetime.fromtimestamp(1795584600, UTC), False),
        "seven_day": (0.43, datetime.fromtimestamp(1795575600, UTC), False),
    }


def test_rejected_rate_limit_event_is_a_refusal() -> None:
    result = result_from_messages(_messages(REJECTED_STREAM), exit_code=1)
    assert result.limit_refused is True
    assert result.session_id == "5b0c3a52-3d0e-4c8e-9a51-6c1b7f0e2a11"
    windows = {w.name: (w.utilization, w.rejected) for w in result.usage_windows.windows}
    assert windows == {"five_hour": (1.0, True), "seven_day": (0.61, False)}  # merged: the newer five_hour wins
    assert result.usage_windows.resume_at(1.0) == datetime.fromtimestamp(1795584600, UTC) + timedelta(seconds=90)


def test_limit_error_text_is_a_refusal_without_windows() -> None:
    result = result_from_messages(_messages(LIMIT_ERROR_STREAM), exit_code=1)
    assert result.limit_refused is True
    assert result.usage_windows.windows == ()
    assert result.usage_windows.resume_at(1.0) is None


def test_rejected_event_then_a_successful_result_is_not_a_limit() -> None:
    """Claude Code can go on after a rejected event (extra usage): only a run that failed was cut short."""
    *events, result = _messages(REJECTED_STREAM)
    done = {**result, "is_error": False, "result": "done"}
    assert result_from_messages([*events, done], exit_code=0).limit_refused is False


def test_limit_text_in_a_successful_answer_is_not_a_limit() -> None:
    message = {"type": "result", "subtype": "success", "is_error": False, "result": "added a rate limit to the API"}
    assert result_from_messages([message], exit_code=0).limit_refused is False


def test_missing_binary_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(HarnessError, match="claude not found"):
        _local().build_argv(HarnessRequest(prompt="x", handle=_ws(tmp_path)))


async def test_run_streams_transcript_and_messages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")  # a worker started from a Claude Code session
    record = tmp_path / "record.json"
    prompt = "reply with OK\n" + "x" * 50_000  # longer than a Windows command line
    env = {"FAKE_STREAM": str(OK_STREAM), "FAKE_RECORD": str(record), "FAKE_STDERR": "noise on stderr\n"}
    request = HarnessRequest(prompt=prompt, handle=_ws(tmp_path), model="haiku", max_turns=2, env=env)
    transcript = tmp_path / "out" / "transcript.jsonl"
    seen: list[dict[str, Any]] = []

    result = await _local(FAKE).run(request, transcript, seen.append)

    assert result.final_message == "OK"
    assert result.is_error is False
    assert result.session_id == "80ea6d1c-fe93-46a2-866a-e0872757af8d"
    assert transcript.read_text(encoding="utf-8") == OK_STREAM.read_text(encoding="utf-8")
    assert [m["type"] for m in seen] == ["system", "assistant", "rate_limit_event", "result"]
    recorded = json.loads(record.read_text(encoding="utf-8"))
    assert recorded["prompt"] == prompt
    assert recorded["argv"][:4] == ["-p", "--output-format", "stream-json", "--verbose"]
    assert recorded["disable_auto_memory"] == "1"
    assert recorded["entrypoint"] is None  # never inherited: Claude Code reports its own


async def test_cancel_kills_process_and_keeps_transcript(tmp_path: Path) -> None:
    request = HarnessRequest(prompt="go", handle=_ws(tmp_path), env={"FAKE_STREAM": str(OK_STREAM), "FAKE_HANG": "1"})
    transcript = tmp_path / "t.jsonl"
    started = asyncio.Event()
    task = asyncio.create_task(
        _local(FAKE).run(request, transcript, lambda _m: started.set()),
    )
    await asyncio.wait_for(started.wait(), 30)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 30)  # returns only once the fake process has been killed and reaped
    assert transcript.read_text(encoding="utf-8").splitlines() == OK_STREAM.read_text(encoding="utf-8").splitlines()[:1]


@pytest.mark.parametrize("tools", [["Bash(make&calc)"], ["Bash(echo %PATH%)"], ['Bash("x")']])
def test_batch_wrapper_rejects_cmd_special_characters(tmp_path: Path, tools: list[str]) -> None:
    harness = _local([str(tmp_path / "claude.cmd")])
    with pytest.raises(HarnessError, match="unsafe"):
        harness.build_argv(HarnessRequest(prompt="x", handle=_ws(tmp_path), allowed_tools=tools))


def test_native_binary_allows_any_argument(tmp_path: Path) -> None:
    harness = _local([str(tmp_path / "claude.exe")])
    argv = harness.build_argv(HarnessRequest(prompt="x", handle=_ws(tmp_path), allowed_tools=["Bash(a&b)"]))
    assert argv[-1] == "Bash(a&b)"


async def test_missing_cwd_raises_harness_error(tmp_path: Path) -> None:
    request = HarnessRequest(prompt="x", handle=_ws(tmp_path / "missing"))
    with pytest.raises(HarnessError, match="cannot start"):
        await _local(FAKE).run(request, tmp_path / "t.jsonl")


async def test_process_that_ignores_stdin_is_not_a_crash(tmp_path: Path) -> None:
    request = HarnessRequest(prompt="x" * 4_000_000, handle=_ws(tmp_path), env={"FAKE_SKIP_STDIN": "1"})
    result = await _local(FAKE).run(request, tmp_path / "t.jsonl")
    assert result.stop_reason == "no_result"
    assert result.exit_code == 1


async def test_overlong_line_is_dropped_and_stream_continues(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    longest = max(len(line.encode("utf-8")) for line in OK_STREAM.read_text(encoding="utf-8").splitlines())
    monkeypatch.setattr(process, "LINE_LIMIT", longest)
    request = HarnessRequest(
        prompt="go", handle=_ws(tmp_path), env={"FAKE_STREAM": str(OK_STREAM), "FAKE_LONG_LINE": str(longest * 3 + 1)}
    )
    transcript = tmp_path / "t.jsonl"
    result = await _local(FAKE).run(request, transcript)
    lines = transcript.read_text(encoding="utf-8").splitlines()
    assert lines[1:] == OK_STREAM.read_text(encoding="utf-8").splitlines()  # the long line leaves only a marker
    assert longest * 3 > max(len(line) for line in lines)
    assert result.final_message == "OK"
