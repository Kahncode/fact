"""`fact-harness codex`: recorded `--json` streams into events and a result, the answer schema, argv and sandbox."""

from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fact.core.harness_protocol import HarnessRequest, ToolCallEvent, ToolDenial, ToolResultEvent
from fact.harness.codex.adapter import build_argv, build_env
from fact.harness.codex.errors import CredentialError, HarnessError
from fact.harness.codex.result import protocol_result
from fact.harness.codex.schema import answer_from, strict_schema
from fact.harness.codex.stream import Collector, EventTranslator, parse_line

FIXTURES = Path(__file__).parent / "fixtures"
SESSION = "01a2404d-f1ec-7f71-a4e5-902c4b7c057c"  # the thread id of codex_stream_ok.jsonl
SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "blocked"]},
        "summary": {"type": "string"},
        "question": {"type": "string"},
        "follow_ups": {
            "type": "array",
            "items": {"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}}},
        },
    },
    "required": ["status", "summary"],
}


def stream(name: str) -> list[dict[str, Any]]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [e for line in lines if (e := parse_line(line)) is not None]


def collect(name: str) -> Collector:
    collector = Collector()
    for event in stream(name):
        collector.add(event)
    return collector


def _result(name: str, exit_code: int = 0, tmp: Path = Path("/nonexistent")) -> Any:  # noqa: ANN401
    return protocol_result(collect(name), HarnessRequest(prompt="x", answer_schema=SCHEMA), tmp, exit_code)


def test_an_answered_session_gives_its_answer_and_usage_with_no_cost() -> None:
    result = _result("codex_stream_ok.jsonl")

    assert (result.end, result.session_id) == ("answered", SESSION)
    assert result.answer == {"status": "done", "summary": "Updated the README."}  # the optional null dropped
    usage = result.usage
    assert (usage.tokens_in, usage.tokens_out, usage.cache_read_tokens) == (24763, 122, 24448)
    assert usage.cost_usd is None
    assert usage.turns == 1  # without its session file, the turns Codex completed
    assert result.denied_tools == [ToolDenial(tool_name="shell", tool_input={"command": "/bin/bash -lc 'rm -rf /'"})]


def test_an_answered_session_s_final_message_is_the_text_before_its_answer_else_the_answer() -> None:
    collector = collect("codex_stream_ok.jsonl")
    answer = collector.last_message
    request = HarnessRequest(prompt="x", answer_schema=SCHEMA)
    assert protocol_result(collector, request, Path(), 0).final_message == answer  # no text before it

    collector.add({"type": "item.completed", "item": {"type": "agent_message", "text": "**Round 1**: which store?"}})
    collector.add({"type": "item.completed", "item": {"type": "agent_message", "text": answer}})
    assert protocol_result(collector, request, Path(), 0).final_message == "**Round 1**: which store?"


def test_events_name_the_session_and_each_tool_call_once_with_its_result() -> None:
    translator = EventTranslator()
    events = [e for message in stream("codex_stream_ok.jsonl") for e in translator.events(message)]

    names = [e.event for e in events]
    assert names[0] == "session"
    assert names[-2:] == ["usage", "progress"]
    calls = [e for e in events if isinstance(e, ToolCallEvent)]
    results = [e for e in events if isinstance(e, ToolResultEvent)]
    assert [(c.id, c.name) for c in calls] == [("item_1", "shell"), ("item_2", "shell"), ("item_3", "apply_patch")]
    assert [(r.id, r.is_error) for r in results] == [("item_1", False), ("item_2", True), ("item_3", False)]
    assert results[0].output == " M README.md\n"
    assert any(e.event == "message" and e.role == "assistant" for e in events)


@pytest.mark.parametrize(
    ("fixture", "end"),
    [
        ("codex_stream_unauthorized.jsonl", "credential_error"),
        ("codex_stream_usage_limit.jsonl", "rate_limited"),
        ("codex_stream_rate_limited.jsonl", "rate_limited"),
    ],
)
def test_a_refused_key_or_a_limit_ends_the_session_as_such(fixture: str, end: str) -> None:
    result = _result(fixture, exit_code=1)
    assert result.end == end
    assert result.answer is None
    assert result.final_message == stream(fixture)[-1]["error"]["message"]


def test_a_session_ending_without_a_json_answer_is_no_answer() -> None:
    collector = collect("codex_stream_ok.jsonl")
    collector.last_message = "I updated the README."
    assert protocol_result(collector, HarnessRequest(prompt="x", answer_schema=SCHEMA), Path(), 0).end == "no_answer"


def test_codex_that_never_started_a_session_is_an_error_with_its_stderr() -> None:
    result = protocol_result(Collector(), HarnessRequest(prompt="x"), Path(), 1, "Error: thread/resume failed\n")
    assert (result.end, result.final_message) == ("error", "Error: thread/resume failed")


def test_the_strict_schema_requires_every_property_and_its_answer_matches_the_step_s_schema() -> None:
    strict = strict_schema(SCHEMA)

    assert strict["required"] == ["status", "summary", "question", "follow_ups"]
    assert strict["additionalProperties"] is False
    item = strict["properties"]["follow_ups"]["anyOf"][0]["items"]
    assert (item["required"], item["additionalProperties"]) == (["title", "body"], False)
    answer = '{"status":"blocked","summary":"s","question":null,"follow_ups":[{"title":"t","body":null}]}'
    jsonschema.validate(__import__("json").loads(answer), strict)  # what the model gives under the strict schema
    parsed = answer_from(answer, SCHEMA)
    assert parsed == {"status": "blocked", "summary": "s", "follow_ups": [{"title": "t"}]}
    jsonschema.validate(parsed, SCHEMA)  # and what the runner validates


def _argv(**request: Any) -> list[str]:  # noqa: ANN401
    return build_argv(HarnessRequest.model_validate({"prompt": "x", **request}), ["codex"], Path("/s.json"))


def _sandbox(**request: Any) -> str:  # noqa: ANN401
    argv = _argv(**request)
    return next(argv[i + 1] for i, a in enumerate(argv) if a == "-c" and argv[i + 1].startswith("sandbox_mode="))


@pytest.mark.parametrize(
    ("request_", "mode"),
    [
        ({}, "workspace-write"),
        ({"isolation": "container"}, "danger-full-access"),
        ({"isolation": "container", "tools": ["shell"]}, "read-only"),
        ({"isolation": "container", "tools": ["shell", "apply_patch"]}, "workspace-write"),
        ({"isolation": "container", "permission_mode": "read-only"}, "read-only"),
        ({"isolation": "container", "permission_mode": "bypassPermissions"}, "danger-full-access"),  # not Codex's
        ({"arguments": ["--sandbox", "read-only"], "tools": ["apply_patch"]}, "read-only"),
        ({"arguments": ["-c", 'sandbox_mode="read-only"']}, "read-only"),
    ],
)
def test_the_sandbox_comes_from_the_arguments_then_the_mode_then_the_tools(request_: dict, mode: str) -> None:
    assert _sandbox(**request_) == f'sandbox_mode="{mode}"'


def test_full_access_outside_a_container_is_refused() -> None:
    with pytest.raises(HarnessError, match="only a container"):
        _argv(arguments=["-s", "danger-full-access"])


def test_a_new_session_reads_the_prompt_from_stdin_and_a_resume_names_its_session() -> None:
    new = _argv(model="gpt-5.1-codex", arguments=["-s", "read-only", "--ignore-rules"], tools=["shell"])
    resumed = _argv(resume_session_id=SESSION)

    assert new[:4] == ["codex", "exec", "--json", "--skip-git-repo-check"]
    assert new[-1] == "-"
    assert "-s" not in new  # `exec resume` takes no `--sandbox`: always passed as `-c sandbox_mode=...`
    assert new[new.index("--model") + 1] == "gpt-5.1-codex"
    assert new[new.index("--output-schema") + 1] == str(Path("/s.json"))
    assert 'web_search="disabled"' in new
    assert "--ignore-rules" in new
    assert resumed[:3] == ["codex", "exec", "resume"]
    assert resumed[-2:] == [SESSION, "-"]


def test_the_environment_sets_the_workspace_s_home_and_needs_a_key(tmp_path: Path) -> None:
    env = build_env(tmp_path, {"CODEX_API_KEY": "k", "CODEX_HOME": "/home/me/.codex", "PATH": "/bin"})
    assert env == {"CODEX_API_KEY": "k", "CODEX_HOME": str(tmp_path), "PATH": "/bin"}
    with pytest.raises(CredentialError, match="CODEX_API_KEY"):
        build_env(tmp_path, {"PATH": "/bin"})

    (tmp_path / "auth.json").write_text("{}", encoding="utf-8")  # a login: the key the runner gives empty is left out
    assert "CODEX_API_KEY" not in build_env(tmp_path, {"PATH": "/bin", "CODEX_API_KEY": ""})


def test_the_folders_a_session_may_also_write_are_roots_of_its_sandbox() -> None:
    argv = _argv(writable_folders=["/work space/chat-files"])
    assert 'sandbox_workspace_write.writable_roots=["/work space/chat-files"]' in argv
