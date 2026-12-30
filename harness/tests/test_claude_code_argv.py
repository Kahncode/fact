"""`fact-harness claude-code`: the command line and the environment it runs `claude` with."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import HarnessRequest
from fact.harness.claude_code.adapter import CredentialError, HarnessError, build_argv, build_env

OAUTH = "sk-ant-oat01-fake"
CONTAINER = {"isolation": "container"}


def _argv(**request: Any) -> list[str]:  # noqa: ANN401
    return build_argv(HarnessRequest.model_validate({"prompt": "x", **request}), ["claude"])


def _mode(**request: Any) -> str:  # noqa: ANN401
    argv = _argv(**request)
    return argv[argv.index("--permission-mode") + 1]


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
        build_env(request, Path("/workspace"), {"X": "1", "ANTHROPIC_API_KEY": ""})


def test_a_container_signs_in_with_an_api_key_alone_and_a_sign_in_given_empty_is_left_out() -> None:
    request = HarnessRequest(prompt="x", isolation="container")
    env = build_env(request, Path("/workspace"), {"CLAUDE_CODE_OAUTH_TOKEN": "", "ANTHROPIC_API_KEY": "sk-fake"})
    assert (env["ANTHROPIC_API_KEY"], "CLAUDE_CODE_OAUTH_TOKEN" in env) == ("sk-fake", False)


def test_a_local_session_uses_your_own_login_and_config() -> None:
    env = build_env(HarnessRequest(prompt="x"), Path("/ws"), {"X": "1"})
    assert env == {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "X": "1"}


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


def test_the_folders_a_session_may_also_write_are_added_to_its_own() -> None:
    argv = _argv(writable_folders=["/work space/chat-files"])
    at = argv.index("--add-dir")
    assert argv[at + 1] == "/work space/chat-files"
    assert argv[at + 2].startswith("--")  # the flag takes several values
