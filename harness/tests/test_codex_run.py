"""`fact-harness codex` end to end against a fake `codex`: the protocol's files, the session file, a moved resume."""

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult, parse_event
from fact.harness.codex.adapter import run_codex
from fact.harness.protocol_io import Events

FIXTURES = Path(__file__).parent / "fixtures"
OK_STREAM = FIXTURES / "codex_stream_ok.jsonl"
FAKE = [sys.executable, str(FIXTURES / "fake_codex.py")]
SESSION = "01a2404d-f1ec-7f71-a4e5-902c4b7c057c"  # the thread id of codex_stream_ok.jsonl
SCHEMA = {
    "type": "object",
    "properties": {"status": {"type": "string"}, "summary": {"type": "string"}, "question": {"type": "string"}},
    "required": ["status", "summary"],
}


class Run:
    """Sessions in `tmp_path/ws`, their events in `tmp_path/events.jsonl`."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.cwd = tmp_path / "ws"
        self.cwd.mkdir()
        self.events_path = tmp_path / "events.jsonl"
        self.record = tmp_path / "record.json"
        monkeypatch.setenv("FAKE_STREAM", str(OK_STREAM))
        monkeypatch.setenv("FAKE_RECORD", str(self.record))
        monkeypatch.setenv("CODEX_API_KEY", "sk-fake")
        monkeypatch.setenv("CODEX_HOME", str(tmp_path / "my-own-codex"))  # this machine's own: never used

    async def __call__(self, **request: Any) -> HarnessResult:  # noqa: ANN401
        events = Events(self.events_path.open("a", encoding="utf-8", newline="\n"))
        try:
            return await run_codex(HarnessRequest(prompt="go", answer_schema=SCHEMA, **request), events, FAKE, self.cwd)
        finally:
            events.close()

    def events(self) -> list[Any]:
        return [parse_event(line) for line in self.events_path.read_text(encoding="utf-8").splitlines()]

    def recorded(self) -> dict[str, Any]:
        return json.loads(self.record.read_text(encoding="utf-8"))


def put_back_alone(saved: str, workspace: Path) -> None:
    """Tear the workspace down and put the session's file back at its path, alone in a fresh home (a long wait)."""
    kept = Path(saved).read_bytes()
    shutil.rmtree(workspace)
    workspace.mkdir()
    Path(saved).parent.mkdir(parents=True)
    Path(saved).write_bytes(kept)


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    return Run(tmp_path, monkeypatch)


async def test_a_session_answers_and_names_its_file_with_turns_and_peak_context_from_it(
    run: Run, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    result = await run(isolation="container")

    assert (result.end, result.session_id) == ("answered", SESSION)
    assert result.answer == {"status": "done", "summary": "Updated the README."}
    (session_file,) = result.session_files
    assert Path(session_file).is_relative_to(run.cwd / ".codex-home" / "sessions")
    assert (result.usage.turns, result.usage.peak_context_tokens) == (2, 14763)  # two calls, a repeated count
    assert (result.usage.tokens_in, result.usage.cost_usd) == (24763, None)
    assert capsysbinary.readouterr().out.decode() == OK_STREAM.read_text(encoding="utf-8")  # the raw transcript
    assert [e.event for e in run.events()][:2] == ["message", "session"]
    recorded = run.recorded()
    assert (recorded["prompt"], recorded["home"], recorded["api_key"]) == (
        "go",
        str(run.cwd / ".codex-home"),
        "sk-fake",
    )
    strict = json.loads((run.cwd / ".codex-home" / "fact-answer-schema.json").read_text(encoding="utf-8"))
    assert strict["required"] == ["status", "summary", "question"]


async def test_a_session_records_the_codex_version_and_the_model_its_turns_ran_on(run: Run) -> None:
    result = await run(isolation="container", model="gpt-5.1-codex")
    assert (result.harness_version, result.served_model) == ("0.46.0", "gpt-5.1-codex")


async def test_what_codex_does_not_report_stays_none(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_VERSION", "")
    monkeypatch.setenv("FAKE_MODEL", "")
    result = await run(isolation="container")
    assert result.end == "answered"
    assert (result.harness_version, result.served_model) == (None, None)


async def test_a_saved_session_resumes_in_a_fresh_workspace(run: Run) -> None:
    (saved,) = (await run(isolation="container")).session_files
    put_back_alone(saved, run.cwd)

    resumed = await run(isolation="container", resume_session_id=SESSION)

    assert (resumed.end, resumed.session_id, resumed.session_files) == ("answered", SESSION, [saved])
    assert run.recorded()["argv"][:2] == ["exec", "resume"]


async def test_a_session_started_at_the_root_resumes_in_the_clone_its_files_kept_at_the_root(run: Run) -> None:
    clone = run.cwd / "répo one"
    clone.mkdir()
    await run(isolation="container")

    resumed = await run(isolation="container", resume_session_id=SESSION, working_directory="répo one")

    assert (resumed.end, resumed.session_id) == ("answered", SESSION)
    assert Path(run.recorded()["cwd"]) == clone
    (saved,) = resumed.session_files
    assert Path(saved).is_relative_to(run.cwd / ".codex-home")
    assert not any(clone.iterdir())  # nothing of the harness's in the clone


async def test_a_resumed_session_counts_only_its_own_model_calls_tokens_and_cost(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_MODEL", "gpt-6.2-sol")
    first = await run(isolation="container")
    put_back_alone(first.session_files[0], run.cwd)

    resumed = await run(isolation="container", resume_session_id=SESSION)

    # the file and Codex's totals hold the first invocation's too: not counted again
    assert resumed.usage == first.usage
    assert (resumed.usage.turns, resumed.usage.peak_context_tokens, resumed.usage.tokens_in) == (2, 14763, 24763)
    assert resumed.usage.cost_usd == pytest.approx((315 * 2.00 + 24448 * 0.10 + 122 * 10.00) / 1e6)
    # nor in its `usage` events, what a step cut short records
    *_, reported = (e.usage for e in run.events() if e.event == "usage")
    assert (reported.tokens_in, reported.tokens_out) == (first.usage.tokens_in, first.usage.tokens_out)
    assert reported.cost_usd == first.usage.cost_usd


async def test_a_resume_without_its_session_file_is_an_error(run: Run) -> None:
    result = await run(isolation="container", resume_session_id=SESSION)
    assert result.end == "error"
    assert "no rollout found" in result.final_message


async def test_a_missing_key_is_a_credential_error(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CODEX_API_KEY")
    result = await run(isolation="container")
    assert result.end == "credential_error"
    assert "CODEX_API_KEY" in result.final_message
