"""
Codex signed in with a ChatGPT plan: sessions share the machine's one login file, and what a failed refresh does.

The messages are codex-cli 0.180.0's own. The fake `codex` reads them from the login file, as the real one's failure
follows from it, and the waits are a stand-in that changes the file when the test says.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fact.core.harness_protocol import HarnessRequest, HarnessResult, parse_event
from fact.core.harness_spec import LOGIN_ENV
from fact.harness.codex import login as codex_login
from fact.harness.codex.adapter import run_codex
from fact.harness.protocol_io import Events

FIXTURES = Path(__file__).parent / "fixtures"
FAKE = [sys.executable, str(FIXTURES / "fake_codex.py")]
SESSION = "01a2404d-f1ec-7f71-a4e5-902c4b7c057c"  # the thread id of codex_stream_ok.jsonl
SCHEMA = {"type": "object", "properties": {"status": {"type": "string"}, "summary": {"type": "string"}}}
ALREADY_USED = (
    "Your access token could not be refreshed because your refresh token was already used."
    " Please log out and sign in again."
)
SERVER_ERROR = "Failed to refresh token: 500 Internal Server Error"
UNREACHABLE = "error sending request for url (https://auth.openai.com/oauth/token)"


class Machine:
    """One machine's login file, the sessions run on it and the waits between their tries."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._tmp_path = tmp_path
        self.login = tmp_path / "home" / "codex" / "auth.json"
        self.login.parent.mkdir(parents=True)
        self.waits: list[float] = []
        self.on_wait: Callable[[int], None] = lambda _n: None  # called with the number of waits so far
        monkeypatch.setattr(codex_login, "SLEEP", self._sleep)
        monkeypatch.setenv("FAKE_STREAM", str(FIXTURES / "codex_stream_ok.jsonl"))
        monkeypatch.setenv("FAKE_CALLS", str(tmp_path / "calls.jsonl"))
        monkeypatch.setenv(LOGIN_ENV, str(self.login))
        monkeypatch.setenv("CODEX_API_KEY", "")
        self.sign_in(tokens="first")

    async def _sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.on_wait(len(self.waits))

    def sign_in(self, **content: Any) -> None:  # noqa: ANN401
        self.login.write_text(json.dumps(content), encoding="utf-8")

    async def session(self, workspace: str = "ws") -> HarnessResult:
        root = self._tmp_path / workspace
        root.mkdir(exist_ok=True)
        events = Events((self._tmp_path / "events.jsonl").open("a", encoding="utf-8", newline="\n"))
        try:
            return await run_codex(HarnessRequest(prompt="go", answer_schema=SCHEMA), events, FAKE, root)
        finally:
            events.close()

    def calls(self) -> list[dict[str, Any]]:
        lines = (self._tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def prompts_shown(self) -> int:
        lines = (self._tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()
        return sum(e.event == "message" and e.role == "user" for e in map(parse_event, lines))


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    return Machine(tmp_path, monkeypatch)


async def test_a_refresh_in_one_session_is_the_login_every_other_reads(machine: Machine, tmp_path: Path) -> None:
    assert [(await machine.session(name)).end for name in ("ws", "ws é 2")] == ["answered", "answered"]

    (tmp_path / "ws" / ".codex-home" / "auth.json").write_text('{"tokens": "second"}', encoding="utf-8")
    await machine.session("ws é 2")

    assert [call["login"]["tokens"] for call in machine.calls()] == ["first", "first", "second"]


async def test_a_session_with_a_key_drops_the_login_an_earlier_one_linked(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    await machine.session()
    monkeypatch.delenv(LOGIN_ENV)
    monkeypatch.setenv("CODEX_API_KEY", "sk-fake")
    assert (await machine.session()).end == "answered"
    assert machine.calls()[-1]["login"] == {}
    assert machine.login.is_file()  # the machine's own stays


async def test_a_reused_refresh_token_is_tried_again_once_the_login_file_has_changed(machine: Machine) -> None:
    machine.sign_in(fails=ALREADY_USED)
    machine.on_wait = lambda n: machine.sign_in(tokens="winner") if n == 3 else None  # noqa: PLR2004

    result = await machine.session()

    assert result.end == "answered"
    assert len(machine.calls()) == 2  # noqa: PLR2004 - not before the file changed
    assert machine.prompts_shown() == 1


async def test_a_reused_refresh_token_nothing_replaces_is_no_credential_error(machine: Machine) -> None:
    machine.sign_in(fails=ALREADY_USED)
    result = await machine.session()
    assert result.end == "error"
    assert "fact runner configure" in result.final_message
    assert len(machine.calls()) == 1


@pytest.mark.parametrize("message", [SERVER_ERROR, UNREACHABLE])
async def test_a_refresh_openai_did_not_answer_is_tried_again_with_a_backoff(machine: Machine, message: str) -> None:
    machine.sign_in(fails=message)
    machine.on_wait = lambda n: machine.sign_in(tokens="first") if n == 3 else None  # noqa: PLR2004

    assert (await machine.session()).end == "answered"

    assert machine.waits == sorted(set(machine.waits))  # each wait longer than the last
    assert len(machine.calls()) == len(machine.waits) + 1 == 4  # noqa: PLR2004


async def test_a_refresh_openai_never_answers_ends_as_an_error(machine: Machine) -> None:
    machine.sign_in(fails=SERVER_ERROR)
    assert (await machine.session()).end == "error"
    assert len(machine.calls()) == len(codex_login.BACKOFF_S) + 1


@pytest.mark.parametrize(
    "because", [" because your refresh token has expired", " because your refresh token was revoked", ""]
)
async def test_a_login_to_make_again_is_a_credential_error_at_once(machine: Machine, because: str) -> None:
    message = f"Your access token could not be refreshed{because}. Please log out and sign in again."
    machine.sign_in(fails=message)
    result = await machine.session()
    assert (result.end, result.final_message) == ("credential_error", message)
    assert (len(machine.calls()), machine.waits) == (1, [])


async def test_a_session_that_had_worked_goes_on_instead_of_starting_over(machine: Machine) -> None:
    machine.sign_in(fails=SERVER_ERROR, works=True)
    machine.on_wait = lambda _n: machine.sign_in(tokens="first")

    result = await machine.session()

    assert (result.end, result.session_id) == ("answered", SESSION)
    first, second = machine.calls()
    assert first["prompt"] == "go"
    assert second["argv"][:2] == ["exec", "resume"]
    assert second["prompt"] != "go"


async def test_a_login_that_is_not_there_is_a_credential_error_before_codex_starts(machine: Machine) -> None:
    machine.login.unlink()
    result = await machine.session()
    assert result.end == "credential_error"
    assert "fact runner configure" in result.final_message
