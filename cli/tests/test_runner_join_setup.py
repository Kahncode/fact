"""
What `fact runner join` and `configure` ask a person, and what the answers change on the machine.

The person is `Person`, which answers by the question's words; the machine (Docker, its size, the harnesses) is a
stand-in, and nothing is installed or started.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from fact.cli import harness_setup, machine_size, prompts, runner_join
from fact.cli.harness_setup import CLAUDE, CODEX, secret_problem
from fact.cli.main import app
from fact.cli.prompts import Option
from fact.cli.runner_setup import AGAIN, ANYWAY, LOCAL
from runner_home_fakes import (
    API,
    FakeService,
    StandInApi,
    _config,
    _join,
    api,  # noqa: F401 - fixture
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from typer.testing import CliRunner

CLAUDE_TOKEN = "sk-ant-oat01-" + "x" * 20
JOIN = ["runner", "join", "--api", API, "--pool", "acme/docker", "--token", "tok-acme"]


class Person:
    """Answers each question whose text holds a key of `answers` (a list: one by one), else takes its default."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {}
        self.asked: list[str] = []
        self.told: list[str] = []
        self.offered: dict[str, Any] = {}

    def _answer(self, question: str, default: Any) -> Any:  # noqa: ANN401 - whatever the question is for
        self.asked.append(question)
        self.offered[question] = default
        for words, answer in self.answers.items():
            if words in question:
                found = answer.pop(0) if isinstance(answer, list) else answer
                if isinstance(found, BaseException):
                    raise found
                return found
        return default

    def say(self, line: str) -> None:
        self.told.append(line)

    def select(self, question: str, options: Sequence[Option[Any]], default: Any) -> Any:  # noqa: ANN401
        answer = self._answer(question, default)
        assert answer in [o.value for o in options]
        return answer

    def pick(self, question: str, options: Sequence[Option[Any]], picked: Sequence[Any], locked: Sequence[Any]) -> Any:  # noqa: ANN401
        chosen = self._answer(question, picked)
        return [o.value for o in options if o.value in locked or o.value in chosen]

    def number(self, question: str, default: int) -> int:
        return self._answer(question, default)

    def confirm(self, question: str, *, default: bool = True) -> bool:
        return self._answer(question, default)

    def secret(self, question: str, problem: Callable[[str], str]) -> str:
        value = self._answer(question, "")
        assert problem(value) == ""
        return value


@pytest.fixture
def person(monkeypatch: pytest.MonkeyPatch) -> Person:
    found = Person()
    monkeypatch.setattr(runner_join, "PROMPTS", lambda: found)
    monkeypatch.setattr(prompts, "interactive", lambda: True)
    monkeypatch.setattr(runner_join, "wait_connected", lambda *_a, **_k: True)
    return found


@pytest.fixture(autouse=True)
def machine(monkeypatch: pytest.MonkeyPatch) -> dict[str, str | None]:
    """Stand in for the machine: what `docker info` and `git lfs` answer, and the commands it has."""
    has: dict[str, str | None] = {"docker": f"4 {16 * machine_size.GIB}", "git": "git-lfs/3", "claude": "/bin/claude"}
    monkeypatch.setattr(machine_size, "RUN", lambda argv: has[argv[0]])
    monkeypatch.setattr(harness_setup, "find", has.get)
    monkeypatch.setattr(harness_setup, "RUN", lambda _argv: 0)
    return has


def _run(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result.output


def test_join_asks_for_all_the_machine_needs_and_never_shows_a_secret(
    home: Path, api: StandInApi, person: Person, service: FakeService
) -> None:
    api.secrets["acme"] = ["CLAUDE_CODE_OAUTH_TOKEN"]
    person.answers = {"runs at once": 3, "CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN}

    output = _run(*JOIN)

    assert person.offered["How many runs at once on this machine?"] == 4  # 4 CPUs, 16 GB  # noqa: PLR2004
    runner = _config(home)["runner"]
    assert runner["slots"] == 3  # noqa: PLR2004
    assert runner["pools"] == [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1", "type": "docker"}]
    assert f"CLAUDE_CODE_OAUTH_TOKEN={CLAUDE_TOKEN}" in (home / ".env").read_text(encoding="utf-8")
    assert service.calls == ["install", "start"]
    assert CLAUDE_TOKEN not in output + "".join(person.told) + (home / "fact.yaml").read_text(encoding="utf-8")


def test_a_second_project_is_asked_only_what_the_machine_does_not_have(
    home: Path, api: StandInApi, person: Person
) -> None:
    api.secrets = {"acme": ["CLAUDE_CODE_OAUTH_TOKEN"], "beta": ["CLAUDE_CODE_OAUTH_TOKEN"]}
    person.answers = {"CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN}
    _run(*JOIN)
    person.asked.clear()

    _join("--pool", "beta/box", "--token", "tok-beta")

    assert not any("at once" in q or "hidden" in q for q in person.asked)  # its slots and its token are the machine's
    assert any("already in" in q for q in person.asked)
    assert [p["pool"] for p in _config(home)["runner"]["pools"]] == ["acme/docker", "beta/box"]


def test_a_secret_for_one_project_goes_in_its_own_file(home: Path, api: StandInApi, person: Person) -> None:
    api.secrets["acme"] = ["CODEX_API_KEY"]
    person.answers = {"CODEX_API_KEY (": "sk-acme", "Use this CODEX_API_KEY": False}
    _run(*JOIN)
    assert "CODEX_API_KEY=sk-acme" in (home / "pools" / "acme.docker.env").read_text(encoding="utf-8")
    assert "CODEX_API_KEY" not in (home / ".env").read_text(encoding="utf-8")


def test_quitting_keeps_the_secrets_given_and_joins_nothing(
    home: Path, api: StandInApi, person: Person, service: FakeService
) -> None:
    api.secrets["acme"] = ["CLAUDE_CODE_OAUTH_TOKEN", "CODEX_API_KEY"]
    person.answers = {"CLAUDE_CODE_OAUTH_TOKEN (": CLAUDE_TOKEN, "CODEX_API_KEY (": KeyboardInterrupt()}

    output = _run(*JOIN, code=1)

    assert "acme/docker is not joined" in output
    assert CLAUDE_TOKEN in (home / ".env").read_text(encoding="utf-8")
    assert not (home / "fact.yaml").exists()
    assert service.calls == []


@pytest.mark.usefixtures("api")
def test_without_docker_it_checks_again_then_runs_without_a_sandbox(
    home: Path, person: Person, machine: dict[str, str | None]
) -> None:
    machine["docker"] = None
    person.answers = {"Docker does not answer": [AGAIN, LOCAL]}
    _run(*JOIN, "--slots", "1")
    assert _config(home)["runner"]["pools"][0]["type"] == "local"
    assert sum("Docker does not answer" in q for q in person.asked) == 2  # noqa: PLR2004


@pytest.mark.usefixtures("api")
def test_without_docker_it_can_be_finished_anyway(home: Path, person: Person, machine: dict[str, str | None]) -> None:
    machine["docker"] = None
    person.answers = {"Docker does not answer": ANYWAY}
    _run(*JOIN, "--slots", "1")
    assert _config(home)["runner"]["pools"][0]["type"] == "docker"


@pytest.mark.usefixtures("api")
def test_a_factory_pool_is_never_offered_to_run_without_a_sandbox(home: Path, person: Person) -> None:
    _join("--pool", "_factory/docker", "--token", "tok-factory")
    assert not any("How should this machine run" in q for q in person.asked)
    assert _config(home)["runner"]["pools"][0]["type"] == "docker"


@pytest.mark.parametrize(
    ("run_type", "offered"),
    [("local", ["Claude Code", "Codex"]), ("docker", ["Claude Code"])],
)
@pytest.mark.usefixtures("api", "home")
def test_a_missing_harness_is_installed_only_where_it_runs_and_once_agreed(
    person: Person,
    machine: dict[str, str | None],
    monkeypatch: pytest.MonkeyPatch,
    run_type: str,
    offered: list[str],
) -> None:
    machine["claude"] = None
    ran: list[str] = []
    monkeypatch.setattr(harness_setup, "install", lambda h: ran.append(h.name) or True)
    person.answers = {"Which harnesses": [[CLAUDE, CODEX]], "Install Codex": False}

    _run(*JOIN, "--type", run_type, "--slots", "1")

    assert [q.removeprefix("Install ").removesuffix(" now?") for q in person.asked if "Install" in q] == offered
    assert ran == ["Claude Code"]  # Codex was refused


@pytest.mark.usefixtures("api")
def test_yes_asks_nothing(home: Path, person: Person) -> None:
    _run(*JOIN, "--yes")
    assert person.asked == []
    assert _config(home)["runner"]["pools"] == [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1"}]


@pytest.mark.usefixtures("api")
def test_configure_with_an_option_changes_that_alone_and_asks_nothing(home: Path, person: Person) -> None:
    _run(*JOIN, "--yes")
    config = home / "fact.yaml"
    config.write_text(config.read_text(encoding="utf-8").replace("acme/docker\n", "acme/docker\n    memory: 4g\n"))

    _run("runner", "configure", "--slots", "6")
    runner = _config(home)["runner"]
    assert (runner["slots"], runner["pools"][0]["memory"]) == (6, "4g")

    _run("runner", "configure", "--type", "local")
    runner = _config(home)["runner"]
    assert runner["slots"] == 6  # noqa: PLR2004
    assert runner["pools"] == [{"pool": "acme/docker", "token_env": "FACT_POOL_TOKEN_1", "type": "local"}]
    assert person.asked == []


def test_configure_asks_again_with_what_is_set_as_the_defaults(home: Path, api: StandInApi, person: Person) -> None:
    _run(*JOIN, "--yes", "--slots", "5", "--type", "local")
    api.secrets["acme"] = ["CODEX_API_KEY"]
    person.answers = {"CODEX_API_KEY (": "sk-added"}

    _run("runner", "configure")

    assert person.offered["How should this machine run tasks?"] == "local"
    assert person.offered["How many runs at once on this machine?"] == 5  # noqa: PLR2004
    assert "CODEX_API_KEY=sk-added" in (home / ".env").read_text(encoding="utf-8")


@pytest.mark.usefixtures("home", "api")
def test_configure_without_a_terminal_names_what_it_needs() -> None:
    _run(*JOIN)
    assert "--slots" in _run("runner", "configure", code=1)


def test_stop_tells_the_factory_for_every_pool(home: Path, api: StandInApi, service: FakeService) -> None:  # noqa: ARG001
    _run(*JOIN)
    _join("--pool", "beta/box", "--token", "tok-beta")
    service.is_running = True
    assert "shows it disconnected" in _run("runner", "stop")
    assert service.calls[-1] == "stop"
    assert api.stopped == ["tok-acme", "tok-beta"]


@pytest.mark.parametrize(
    ("name", "value", "fine"),
    [
        ("CLAUDE_CODE_OAUTH_TOKEN", CLAUDE_TOKEN, True),
        ("CLAUDE_CODE_OAUTH_TOKEN", "sk-other", False),
        ("CODEX_API_KEY", "two words", False),
        ("CODEX_API_KEY", "", True),  # to add later
    ],
)
def test_a_secrets_form_is_checked(name: str, value: str, *, fine: bool) -> None:
    assert (secret_problem(name)(value) == "") is fine


@pytest.mark.parametrize(("cpus", "memory", "slots"), [(32, 62, 31), (4, 16, 4), (8, 4, 2), (1, 1, 1)])
def test_slots_are_one_per_cpu_or_per_two_gigabytes_whichever_is_fewer(cpus: int, memory: int, slots: int) -> None:
    assert machine_size.MachineSize(cpus, memory).suggested_slots == slots
