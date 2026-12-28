"""`fact-harness pi` against a fake `pi`: the answer tool, the corrective turn, resume, usage and how sessions end."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_commands import AgentCommand, CommandsEvent
from fact.core.harness_protocol import HarnessRequest, HarnessResult, UsageEvent, parse_event
from fact.harness.pi import adapter
from fact.harness.pi.adapter import CORRECTIVE_PROMPT, run_pi
from fact.harness.pi.commands import PiCommands
from fact.harness.pi.extension import SUBMIT_TOOL
from fact.harness.pi.sessions import SESSIONS_DIR
from fact.harness.pi.stream import limit_resets_at
from fact.harness.protocol_io import Events

FAKE = [sys.executable, str(Path(__file__).parent / "fixtures" / "fake_pi.py")]
SCHEMA = {"type": "object", "properties": {"status": {"enum": ["done", "blocked"]}}, "required": ["status"]}
ANSWER = {"status": "done"}
ROUTER = "openrouter/auto-code"
NOW = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)


def assistant(text: str = "", *, stop: str = "stop", error: str | None = None, cost: float = 0.01) -> dict[str, Any]:
    usage = {"input": 100, "output": 20, "cacheRead": 300, "cacheWrite": 50, "cost": {"total": cost}}
    message = {"role": "assistant", "content": [{"type": "text", "text": text}], "usage": usage, "stopReason": stop}
    return {"type": "message_end", "message": message | ({"errorMessage": error} if error else {})}


def submit(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a turn ending on the answer tool: the call, its result, the turn's end."""
    result = {"content": [{"type": "text", "text": "Answer recorded."}], "details": answer}
    return [
        assistant(stop="toolUse"),
        {"type": "tool_execution_start", "toolCallId": "c1", "toolName": SUBMIT_TOOL, "args": answer},
        {"type": "tool_execution_end", "toolCallId": "c1", "toolName": SUBMIT_TOOL, "result": result, "isError": False},
        {"type": "turn_end"},
    ]


TEXT_ONLY = [assistant("I am done."), {"type": "turn_end"}]


class Run:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.cwd = tmp_path / "ws"
        self.cwd.mkdir()
        self.events_path = tmp_path / "events.jsonl"
        self.record = tmp_path / "record.jsonl"
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("FAKE_RECORD", str(self.record))

    def streams(self, *streams: list[dict[str, Any]]) -> None:
        self.monkeypatch.setenv("FAKE_STREAMS", json.dumps(list(streams)))

    async def __call__(self, prompt_override: str = "do it", **request: Any) -> HarnessResult:  # noqa: ANN401
        events = Events(self.events_path.open("a", encoding="utf-8"))
        try:
            harness_request = HarnessRequest(prompt=prompt_override, answer_schema=SCHEMA, **request)
            return await run_pi(harness_request, events, FAKE, self.cwd)
        finally:
            events.close()

    def calls(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]

    def events(self) -> list[Any]:
        return [parse_event(line) for line in self.events_path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    return Run(tmp_path, monkeypatch)


async def test_a_session_answers_through_the_tool_and_records_usage_cost_and_turns(run: Run) -> None:
    run.streams([*TEXT_ONLY, *submit(ANSWER)])
    result = await run(model="moonshotai/kimi-k2", tools=["read", "grep"], arguments=["--provider", "openrouter"])
    assert result.end == "answered"
    assert result.answer == ANSWER
    usage = result.usage
    assert (usage.tokens_in, usage.tokens_out, usage.cache_read_tokens, usage.cache_write_tokens) == (900, 40, 600, 100)
    assert usage.cost_usd == pytest.approx(0.02)
    assert (usage.turns, usage.peak_context_tokens, usage.partial) == (2, 450, False)
    [call] = run.calls()
    argv = call["argv"]
    assert call["prompt"] == "do it"
    assert argv[argv.index("--tools") + 1] == f"read,grep,{SUBMIT_TOOL}"
    assert "-ne" in argv
    assert argv[argv.index("--provider") + 1] == "openrouter"
    folder = run.cwd / SESSIONS_DIR / result.session_id
    assert argv[argv.index("--session-dir") + 1] == str(folder)
    extension = Path(argv[argv.index("-e") + 1])
    assert extension.parent == folder
    assert '"blocked"' in extension.read_text()  # noqa: ASYNC240 - a small file the session wrote
    assert [Path(p).parent for p in result.session_files] == [folder, folder]
    assert any(isinstance(e, UsageEvent) and e.usage.partial for e in run.events())


def served(event: dict[str, Any], response_model: str | None, model: str = ROUTER) -> dict[str, Any]:
    """Return an assistant message as Pi names its models: the one asked for, and the one that answered if another."""
    names = {"model": model} | ({"responseModel": response_model} if response_model else {})
    return {**event, "message": {**event["message"], **names}}


async def test_a_session_records_the_pi_version_and_the_model_asked_for_when_it_answered(run: Run) -> None:
    run.streams([served(TEXT_ONLY[0], None, "moonshotai/kimi-k2"), *submit(ANSWER)])
    result = await run(model="moonshotai/kimi-k2")
    assert (result.harness_version, result.served_model) == ("0.74.0", "moonshotai/kimi-k2")
    assert len(run.calls()) == 1  # `--version` is no session call


@pytest.mark.parametrize(
    ("answered", "listed"),
    [
        (["a", "a", "b"], [("a", 2), ("b", 1)]),  # the most calls, though not the last
        (["b", "a", "b", "a"], [("a", 2), ("b", 2)]),  # a tie: the latest to answer
    ],
)
async def test_a_router_session_records_each_model_that_answered_the_main_one_first(
    run: Run, answered: list[str], listed: list[tuple[str, int]]
) -> None:
    failed = assistant(stop="error", error="503 no provider")
    failed["message"]["usage"] = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "cost": {"total": 0}}
    calls = [served(assistant("text", cost=0.01 * at), model) for at, model in enumerate(answered, start=1)]
    run.streams([served(failed, None), *calls, *submit(ANSWER)[1:]])  # the failed call names the router alone

    result = await run(model=ROUTER)

    models = result.served_models
    assert [(m.model, m.calls) for m in models] == listed
    assert result.served_model == listed[0][0]
    for field in ("tokens_in", "tokens_out", "cache_read_tokens", "cache_write_tokens"):
        assert sum(getattr(m, field) for m in models) == getattr(result.usage, field) > 0
    assert sum(m.cost_usd or 0 for m in models) == pytest.approx(result.usage.cost_usd)


async def test_what_pi_does_not_report_stays_none(run: Run) -> None:
    run.monkeypatch.setenv("FAKE_VERSION", "")
    run.streams(submit(ANSWER))
    result = await run()
    assert result.end == "answered"
    assert (result.harness_version, result.served_model, result.served_models) == (None, None, [])


async def test_a_session_without_the_answer_gets_one_corrective_turn(run: Run) -> None:
    run.streams(TEXT_ONLY, submit(ANSWER))
    result = await run()
    first, second = run.calls()
    assert second["prompt"] == CORRECTIVE_PROMPT
    assert second["argv"][second["argv"].index("--session") + 1] == result.session_files[0]
    assert "--session-id" in first["argv"]
    assert (result.end, result.answer, result.usage.turns) == ("answered", ANSWER, 2)


async def test_a_session_still_without_the_answer_after_the_corrective_turn_ends_no_answer(run: Run) -> None:
    run.streams(TEXT_ONLY)
    result = await run()
    assert len(run.calls()) == 2  # noqa: PLR2004 - the session and its one corrective turn
    assert (result.end, result.answer) == ("no_answer", None)


async def test_a_session_saved_in_another_workspace_resumes_in_this_one(run: Run, tmp_path: Path) -> None:
    session_id = "0b7f6c1e-5a8d-4c2e-9f3a-1d2e3f4a5b6c"
    folder = run.cwd / SESSIONS_DIR / session_id
    folder.mkdir(parents=True)
    file = folder / f"2026-12-04T09-00-00-000Z_{session_id}.jsonl"
    header = {"type": "session", "version": 3, "id": session_id, "cwd": str(tmp_path / "gone")}
    file.write_text(json.dumps(header) + "\n" + json.dumps({"type": "message"}) + "\n", encoding="utf-8")
    run.streams(submit(ANSWER))
    result = await run(resume_session_id=session_id)
    [call] = run.calls()
    assert call["argv"][call["argv"].index("--session") + 1] == str(file)
    assert (result.end, result.session_id) == ("answered", session_id)
    assert file.read_text(encoding="utf-8").splitlines()[1] == json.dumps({"type": "message"})


async def test_a_session_started_at_the_root_resumes_in_the_clone_with_its_skills_approved(run: Run) -> None:
    clone = run.cwd / "répo one"
    clone.mkdir()
    run.streams(submit(ANSWER))
    first = await run()

    resumed = await run(resume_session_id=first.session_id, working_directory="répo one")

    at_root, in_clone = run.calls()
    assert (Path(at_root["cwd"]), Path(in_clone["cwd"])) == (run.cwd, clone)
    assert ("--approve" in at_root["argv"], "--approve" in in_clone["argv"]) == (False, True)
    assert resumed.end == "answered"
    assert all(Path(f).is_relative_to(run.cwd / SESSIONS_DIR) for f in resumed.session_files)
    assert not any(clone.iterdir())  # nothing of the harness's in the clone


async def test_resuming_a_session_that_is_not_there_is_an_error(run: Run) -> None:
    result = await run(resume_session_id="missing-session")
    assert result.end == "error"
    assert not run.record.exists()


@pytest.mark.parametrize(
    ("error", "stderr", "end"),
    [
        (
            '401 {"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}',
            "",
            "credential_error",
        ),
        (None, "No API key found for openrouter.\n", "credential_error"),
        ("429 Rate limit exceeded: free-models-per-day", "", "rate_limited"),
        ("insufficient_quota: You exceeded your current quota", "", "rate_limited"),
        ("400 Invalid request: tool schema", "", "error"),
    ],
)
async def test_how_an_error_ends_the_session(
    run: Run, monkeypatch: pytest.MonkeyPatch, error: str | None, stderr: str, end: str
) -> None:
    if error is None:
        monkeypatch.setenv("FAKE_EXIT", "1")
        monkeypatch.setenv("FAKE_STDERR", stderr)
        run.streams([])
    else:
        run.streams([assistant(stop="error", error=error), {"type": "turn_end"}])
    result = await run()
    assert result.end == end
    assert len(run.calls()) == 1  # an error gets no corrective turn


async def test_a_usage_limit_names_its_reset(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter, "datetime", type("Clock", (), {"now": staticmethod(lambda _tz: NOW)}))
    run.streams([assistant(stop="error", error="usage limit reached, try again in 2h 30m"), {"type": "turn_end"}])
    result = await run()
    assert (result.end, result.limit_resets_at) == ("rate_limited", datetime(2026, 12, 4, 12, 30, tzinfo=UTC))


@pytest.mark.parametrize(
    ("text", "resets_at"),
    [
        ('{"error":{"type":"usage_limit_reached","resets_at":1796385600}}', datetime(2026, 12, 4, 12, 0, tzinfo=UTC)),
        ("Rate limit reached; resets at 2026-12-04T18:00:00Z", datetime(2026, 12, 4, 18, 0, tzinfo=UTC)),
        ("429 Too many requests, retry after 45 seconds", datetime(2026, 12, 4, 10, 0, 45, tzinfo=UTC)),
        ("429 Too many requests", None),
    ],
)
def test_a_limit_reset_is_read_from_the_error_text(text: str, resets_at: datetime | None) -> None:
    assert limit_resets_at(text, NOW) == resets_at


async def test_the_turn_limit_stops_pi_without_a_corrective_turn(run: Run) -> None:
    run.streams([*TEXT_ONLY, *TEXT_ONLY, *TEXT_ONLY])
    result = await run(max_turns=2)
    assert (result.end, result.turn_limit_reached, result.usage.turns) == ("no_answer", True, 2)
    assert len(run.calls()) == 1


async def test_an_interactive_turn_appends_its_instructions_and_reports_the_skills_and_prompts(run: Run) -> None:
    (run.cwd / "répo one").mkdir()
    run.streams(submit(ANSWER))

    await run(instructions="Plan, never push.", working_directory="répo one", prompt_override="/hello Ada")

    (call,) = run.calls()  # the listing is no session
    file = Path(call["argv"][call["argv"].index("--append-system-prompt") + 1])
    assert file.read_text(encoding="utf-8") == "Plan, never push."  # noqa: ASYNC240 - one small file
    assert not file.is_relative_to(run.cwd / "répo one")
    assert call["prompt"] == "/skill:hello Ada"  # the skill's bare name, as Pi names it
    (listed,) = [e for e in run.events() if isinstance(e, CommandsEvent)]
    assert listed.commands == [
        AgentCommand(name="hello", description="Say hello to someone"),
        AgentCommand(name="fix-tests", description="Fix failing tests"),
    ]


@pytest.mark.parametrize(
    ("text", "sent"),
    [
        ("/hello", "/skill:hello"),
        ("/fix-tests now", "/fix-tests now"),  # a prompt template: Pi runs it by its own name
        ("/hellothere Ada", "/hellothere Ada"),
        ("say /hello", "say /hello"),
    ],
)
def test_only_a_prompt_starting_with_a_skill_is_turned_into_pis_skill_command(text: str, sent: str) -> None:
    listed = PiCommands(commands=[], skills=frozenset({"hello"}))
    assert listed.prompt(text) == sent
