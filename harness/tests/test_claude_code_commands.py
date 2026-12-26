"""
Claude Code in an interactive turn given instructions, against a fake `claude`: the commands it lists and refuses.

The instructions reach the system prompt through a file outside every clone; the commands come from `claude`'s answer
to `initialize` (`fixtures/claude_initialize.jsonl`, trimmed from Claude Code 2.1.350's), reported but for built-ins
other than `/compact` and MCP's; such a built-in is refused before the session runs, and a `/compact` that ran
without the model ends `command`, its compaction the notice.
"""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_commands import AgentCommand, CommandsEvent
from fact.core.harness_protocol import HarnessRequest, HarnessResult, parse_event
from fact.harness.claude_code.adapter import run_claude_code
from fact.harness.claude_code.sessions import config_dir, session_file
from fact.harness.protocol_io import Events

FIXTURES = Path(__file__).parent / "fixtures"
FAKE = [sys.executable, str(FIXTURES / "fake_claude.py")]
SESSION = "80ea6d1c-fe93-46a2-866a-e0872757af8d"
CLONE = "répo one"


class Turn:
    """One turn in `tmp_path/ws`, the agent in its clone `répo one`."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = tmp_path / "work space"
        (self.root / CLONE).mkdir(parents=True)
        self.events_path = tmp_path / "events.jsonl"
        self.record = tmp_path / "record.json"
        monkeypatch.setenv("FAKE_STREAM", str(FIXTURES / "claude_stream_ok.jsonl"))
        monkeypatch.setenv("FAKE_RECORD", str(self.record))
        monkeypatch.setenv("FAKE_INITIALIZE", str(FIXTURES / "claude_initialize.jsonl"))
        self.monkeypatch = monkeypatch
        saved = session_file(config_dir(self.root, in_container=False), self.root / CLONE, SESSION)
        saved.parent.mkdir(parents=True)
        saved.write_text("{}\n", encoding="utf-8")  # the session a turn resumes

    async def __call__(self, prompt: str, resume: str | None = None) -> HarnessResult:
        request = HarnessRequest(
            prompt=prompt, instructions="Plan, never push.", resume_session_id=resume, working_directory=CLONE
        )
        events = Events(self.events_path.open("a", encoding="utf-8", newline="\n"))
        try:
            return await run_claude_code(request, events, FAKE, self.root)
        finally:
            events.close()

    def commands(self) -> list[AgentCommand] | None:
        lines = self.events_path.read_text(encoding="utf-8").splitlines()
        found = [e for e in map(parse_event, lines) if isinstance(e, CommandsEvent)]
        return found[-1].commands if found else None

    def recorded(self) -> dict[str, Any]:
        return json.loads(self.record.read_text(encoding="utf-8"))


@pytest.fixture
def turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Turn:
    return Turn(tmp_path, monkeypatch)


async def test_a_turn_takes_its_instructions_from_a_file_outside_the_clone_and_reports_its_commands(turn: Turn) -> None:
    await turn("/hello Ada")

    recorded = turn.recorded()
    assert recorded["prompt"] == "/hello Ada"  # the person's message, the whole prompt
    argv = recorded["argv"]
    file = Path(argv[argv.index("--append-system-prompt-file") + 1])
    assert file.read_text(encoding="utf-8") == "Plan, never push."  # noqa: ASYNC240 - one small file
    assert file.is_relative_to(turn.root)
    assert not file.is_relative_to(turn.root / CLONE)
    assert turn.commands() == [
        AgentCommand(name="hello", description="Say hello to someone", argument_hint="<name>", origin="skill"),
        AgentCommand(
            name="compact",
            description="Free up context by summarizing the conversation so far",
            argument_hint="<optional custom summarization instructions>",
            origin="session",
        ),
    ]


@pytest.mark.parametrize(
    ("prompt", "refused"),
    [("/clear", True), ("/reset now", True), ("/context", True), ("/compact", False), ("/nope x", False)],
)
async def test_a_built_in_other_than_compact_is_refused_before_the_session_runs(
    turn: Turn,
    prompt: str,
    refused: bool,  # noqa: FBT001
) -> None:
    result = await turn(prompt, resume=SESSION)

    assert (result.end == "command" and "not available in a chat" in result.final_message) is refused
    assert turn.record.exists() is not refused  # `claude` never got a refused one
    if refused:
        assert result.session_id == SESSION  # the session goes on as it was


async def test_compact_run_without_the_model_ends_command_with_its_compaction_as_the_notice(
    turn: Turn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_STREAM", str(FIXTURES / "claude_stream_compact.jsonl"))

    compacted = await turn("/compact keep the tasks", resume=SESSION)
    plain = await turn("keep the tasks", resume=SESSION)

    assert (compacted.end, compacted.final_message) == ("command", "Context compacted · 182K → 2.7K tokens")
    assert plain.end == "no_answer"  # a message that is no command, without an answer, is no notice
