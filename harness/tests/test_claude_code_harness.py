"""`fact-harness claude-code`: parsing recorded stream-json fixtures, argv and environment, the session's end."""

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import (
    HarnessRequest,
    MessageEvent,
    SessionEvent,
    ToolCallEvent,
    ToolDenial,
    ToolResultEvent,
)
from fact.harness.claude_code.adapter import CredentialError, HarnessError, build_argv, build_env
from fact.harness.claude_code.collector import Collector, parse_line, protocol_result, result_from_messages
from fact.harness.claude_code.events import EventTranslator

FIXTURES = Path(__file__).parent / "fixtures"
OK_STREAM = FIXTURES / "claude_stream_ok.jsonl"
ERROR_STREAM = FIXTURES / "claude_stream_error.jsonl"
REJECTED_STREAM = FIXTURES / "claude_stream_rejected.jsonl"
LIMIT_ERROR_STREAM = FIXTURES / "claude_stream_limit_error.jsonl"
OAUTH = "sk-ant-oat01-fake"
CONTAINER = {"isolation": "container"}

# values read from the recorded fixtures
OK_TOKENS_OUT = 4
ERROR_TURNS = 2
ERROR_TOKENS_OUT = 395


def messages(path: Path) -> list[dict[str, Any]]:
    return [m for line in path.read_text(encoding="utf-8").splitlines() if (m := parse_line(line)) is not None]


def _argv(**request: Any) -> list[str]:  # noqa: ANN401
    return build_argv(HarnessRequest.model_validate({"prompt": "x", **request}), ["claude"])


def _mode(**request: Any) -> str:  # noqa: ANN401
    argv = _argv(**request)
    return argv[argv.index("--permission-mode") + 1]


def test_ok_fixture_parses_into_an_answered_result_without_an_answer_schema() -> None:
    result = result_from_messages(messages(OK_STREAM), exit_code=0)
    assert result.final_message == "OK"
    assert result.is_error is False
    assert result.usage.tokens_in == 2 + 19489 + 13121
    assert result.usage.tokens_out == OK_TOKENS_OUT
    assert result.usage.cost_usd == pytest.approx(0.00403121)
    assert (result.usage.cache_write_tokens, result.usage.cache_read_tokens) == (19489, 13121)
    assert result.usage.partial is False
    assert protocol_result(result, []).end == "no_answer"  # it never gave the structured answer


def test_max_turns_fixture_is_no_answer_at_the_turn_limit() -> None:
    result = result_from_messages(messages(ERROR_STREAM), exit_code=1)
    assert (result.is_error, result.stop_reason, result.num_turns) == (True, "error_max_turns", ERROR_TURNS)
    assert "Reached maximum number of turns" in result.final_message
    assert result.usage.cost_usd == pytest.approx(0.00427571)
    assert result.usage.tokens_out == ERROR_TOKENS_OUT
    end = protocol_result(result, [])
    assert (end.end, end.turn_limit_reached) == ("no_answer", True)


def test_nonzero_exit_is_an_error_even_with_success_result() -> None:
    result = result_from_messages(messages(OK_STREAM), exit_code=2)
    assert result.is_error is True
    assert protocol_result(result, []).end == "error"


def test_missing_result_reports_stderr_and_session() -> None:
    init = messages(OK_STREAM)[0]
    result = result_from_messages([init], exit_code=1, stderr="Error: not logged in\n")
    assert (result.is_error, result.stop_reason) == (True, "no_result")
    assert result.session_id == init["session_id"]
    assert result.final_message == "Error: not logged in"
    assert result.usage.cost_usd is None  # no result message: Claude Code reported no cost
    assert result.usage.partial is False  # only `init` arrived: the session never ran, nothing was cut short
    assert protocol_result(result, []).end == "error"


def test_claude_killed_by_a_signal_while_the_harness_lives_is_an_error() -> None:
    result = result_from_messages(messages(OK_STREAM)[:1], exit_code=-9)  # the OOM killer, not a worker stopping
    assert protocol_result(result, []).end == "error"


@pytest.mark.parametrize("line", ["", "not json", "[1, 2]", "Warning: something"])
def test_parse_line_skips_non_messages(line: str) -> None:
    assert parse_line(line) is None


def test_argv_has_flags_and_never_the_prompt() -> None:
    argv = _argv(
        prompt="do the thing",
        model="sonnet",
        max_turns=7,
        resume_session_id="abc",
        tools=["Read", "Bash(git status:*)"],
    )
    assert argv[:5] == ["claude", "-p", "--output-format", "stream-json", "--include-partial-messages"]
    assert argv[5:8] == ["--verbose", "--permission-prompts", "none"]
    assert argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--max-turns") + 1] == "7"
    assert argv[argv.index("--resume") + 1] == "abc"
    assert argv[argv.index("--allowedTools") :] == ["--allowedTools", "Read", "Bash(git status:*)"]
    assert "do the thing" not in argv


@pytest.mark.parametrize("isolation", ["none", "container"])
def test_listed_tools_are_the_only_ones_whatever_the_mode(isolation: str) -> None:
    tools = ["Read", "Edit", "Bash(git:*)"]
    argv = _argv(tools=tools, permission_mode="auto", isolation=isolation)
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"  # never bypass: a rule like `Bash(git:*)` holds
    assert argv[argv.index("--tools") + 1 : argv.index("--disallowedTools")] == ["Read", "Edit", "Bash"]
    assert argv[argv.index("--allowedTools") + 1 :] == tools


def test_argv_passes_permission_mode_schema_and_arguments() -> None:
    schema = {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]}
    argv = _argv(permission_mode="auto", answer_schema=schema, arguments=["--effort", "high"])
    assert argv[argv.index("--permission-mode") + 1] == "auto"
    assert json.loads(argv[argv.index("--json-schema") + 1]) == schema
    assert argv[argv.index("--effort") + 1] == "high"


def test_argv_omits_unset_options_and_disallows_self_timers() -> None:
    argv = _argv()
    for flag in ("--model", "--max-turns", "--resume", "--tools", "--allowedTools", "--json-schema"):
        assert flag not in argv
    assert "ScheduleWakeup" in argv[argv.index("--disallowedTools") :]


def test_permission_mode_defaults_to_the_sandbox_and_bypass_needs_a_container() -> None:
    assert _mode() == "auto"
    assert _mode(**CONTAINER) == "bypassPermissions"
    assert _mode(permission_mode="auto", **CONTAINER) == "auto"
    with pytest.raises(HarnessError, match="only a container"):
        _mode(permission_mode="bypassPermissions")


def test_container_command_gets_the_oauth_token_and_a_config_dir_on_the_volume() -> None:
    request = HarnessRequest(prompt="x", isolation="container")
    inherited = {
        "CLAUDE_CODE_OAUTH_TOKEN": OAUTH,
        "CLAUDE_CODE_ENTRYPOINT": "cli",
        "FACT_HARNESS_RESULT": "/r",
        "X": "1",
    }
    assert build_env(request, Path("/workspace"), inherited) == {
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_OAUTH_TOKEN": OAUTH,
        "CLAUDE_CONFIG_DIR": str(Path("/workspace") / ".claude-config"),
        "X": "1",
    }
    with pytest.raises(CredentialError, match="claude setup-token"):
        build_env(request, Path("/workspace"), {"X": "1"})


def test_a_local_session_uses_your_own_login_and_config() -> None:
    env = build_env(HarnessRequest(prompt="x"), Path("/ws"), {"X": "1"})
    assert env == {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "X": "1"}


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
    result = protocol_result(result_from_messages([result_message], exit_code=0), ["/s.jsonl"])
    assert (result.end, result.answer, result.session_files) == ("answered", answer, ["/s.jsonl"])
    assert result.denied_tools == [ToolDenial(tool_name="Write", tool_input={"file_path": "probe.txt", "content": "x"})]


def _part(subtype: str, cost: float, answer: dict[str, Any] | None = None, text: str = "") -> dict[str, Any]:
    return {
        "type": "result",
        "subtype": subtype,
        "is_error": False,
        "session_id": "s-1",
        "num_turns": 3,
        "total_cost_usd": cost,
        "duration_api_ms": 1500,
        "result": json.dumps(answer) if answer else text,
        "structured_output": answer,
    }


def test_a_wakeup_after_the_answer_keeps_the_latest_answer() -> None:
    """Run gh-148-1: blocked, then done, then a timer woke it and it ended in plain text."""
    blocked, done = {"status": "blocked", "summary": "tests running"}, {"status": "done", "summary": "committed"}
    parts = [_part("success", 6.5, blocked), _part("success", 7.0, done), _part("success", 7.07, text="nothing to do")]
    result = protocol_result(result_from_messages(parts, exit_code=0), [])
    assert (result.end, result.answer, result.final_message) == ("answered", done, json.dumps(done))
    assert result.usage.cost_usd == pytest.approx(7.07)  # the whole session, from the last part
    assert result.usage.turns == sum(p["num_turns"] for p in parts)
    assert result.model_time_ms == pytest.approx(4500)  # the model's time over every part


def test_allowed_rate_limit_events_record_windows_without_a_limit() -> None:
    result = protocol_result(result_from_messages(messages(ERROR_STREAM), exit_code=1), [])
    assert result.end != "rate_limited"  # an error, but not the usage limit
    windows = {w.name: (w.utilization, w.resets_at, w.rejected) for w in result.usage_windows.windows}
    assert windows == {
        "five_hour": (0.23, datetime.fromtimestamp(1795584600, UTC), False),
        "seven_day": (0.43, datetime.fromtimestamp(1795575600, UTC), False),
    }


def test_rejected_rate_limit_event_is_rate_limited_with_its_reset() -> None:
    result = protocol_result(result_from_messages(messages(REJECTED_STREAM), exit_code=1), [])
    assert result.end == "rate_limited"
    assert result.session_id == "5b0c3a52-3d0e-4c8e-9a51-6c1b7f0e2a11"
    windows = {w.name: (w.utilization, w.rejected) for w in result.usage_windows.windows}
    assert windows == {"five_hour": (1.0, True), "seven_day": (0.61, False)}  # merged: the newer five_hour wins
    assert result.limit_resets_at == datetime.fromtimestamp(1795584600, UTC)
    assert result.usage_windows.resume_at(1.0) == datetime.fromtimestamp(1795584600, UTC) + timedelta(seconds=90)


def test_limit_error_text_is_rate_limited_without_a_reset() -> None:
    result = protocol_result(result_from_messages(messages(LIMIT_ERROR_STREAM), exit_code=1), [])
    assert (result.end, result.limit_resets_at, result.usage_windows.windows) == ("rate_limited", None, ())


def test_rejected_event_then_a_successful_result_is_not_a_limit() -> None:
    """Claude Code can go on after a rejected event (extra usage): only a run that failed was cut short."""
    *events, result = messages(REJECTED_STREAM)
    done = {**result, "is_error": False, "result": "done"}
    assert result_from_messages([*events, done], exit_code=0).limit_refused is False


def test_limit_text_in_a_successful_answer_is_not_a_limit() -> None:
    message = {"type": "result", "subtype": "success", "is_error": False, "result": "added a rate limit to the API"}
    assert result_from_messages([message], exit_code=0).limit_refused is False


def test_missing_binary_is_a_harness_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    with pytest.raises(HarnessError, match="claude not found"):
        build_argv(HarnessRequest(prompt="x"))


@pytest.mark.parametrize("tools", [["Bash(make&calc)"], ["Bash(echo %PATH%)"], ['Bash("x")']])
def test_batch_wrapper_rejects_cmd_special_characters(tmp_path: Path, tools: list[str]) -> None:
    with pytest.raises(HarnessError, match="unsafe"):
        build_argv(HarnessRequest(prompt="x", tools=tools), [str(tmp_path / "claude.cmd")])


def test_native_binary_allows_any_argument(tmp_path: Path) -> None:
    argv = build_argv(HarnessRequest(prompt="x", tools=["Bash(a&b)"]), [str(tmp_path / "claude.exe")])
    assert argv[-1] == "Bash(a&b)"


def test_a_subagents_events_name_the_call_they_run_under_and_the_session_its_folder() -> None:
    stream = [
        {"type": "system", "subtype": "init", "cwd": "/workspace", "session_id": "s1"},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "agent_1", "name": "Agent"}]}},
        {
            "type": "assistant",
            "parent_tool_use_id": "agent_1",
            "message": {
                "content": [{"type": "text", "text": "Looking."}, {"type": "tool_use", "id": "r1", "name": "Read"}]
            },
        },
        {
            "type": "user",
            "parent_tool_use_id": "agent_1",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "r1", "content": "x"}]},
        },
        {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "agent_1", "content": "done"}]},
        },
    ]
    collector = Collector()
    translator = EventTranslator(collector)
    events = []
    for message in stream:
        collector.add(message)
        events += translator.events(message)

    session = next(e for e in events if isinstance(e, SessionEvent))
    assert session.cwd == "/workspace"
    parents = [(e.event, e.parent_id) for e in events if isinstance(e, MessageEvent | ToolCallEvent | ToolResultEvent)]
    assert parents == [
        ("tool_call", None),
        ("message", "agent_1"),
        ("tool_call", "agent_1"),
        ("tool_result", "agent_1"),
        ("tool_result", None),
    ]
