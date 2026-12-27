"""
Stand-ins shared by the tests of what `fact runner join` and `configure` ask: the person, and the machine.

`Person` answers by the question's words; Docker, git LFS and the harnesses are `machine`'s, and nothing is installed.
"""

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from fact.cli import harness_setup, machine_size, prompts, runner_join
from fact.cli.main import app
from fact.cli.prompts import Option
from runner_home_fakes import API, ROOTLESS
from typer.testing import CliRunner

CLAUDE_TOKEN = "sk-ant-oat01-" + "x" * 20
JOIN = ["runner", "join", "--api", API, "--pool", "acme/docker", "--token", "tok-acme"]


class Person:
    """Answers each question whose text holds a key of `answers` (a list: one by one), else takes its default."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {}
        self.asked: list[str] = []
        self.told: list[str] = []
        self.refused: list[str] = []  # what `text` answers were refused, and asked again
        self.offered: dict[str, Any] = {}
        self.hints: dict[str, list[str]] = {}  # of each choice's options
        self.choices: dict[str, list[Any]] = {}  # their values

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
        self.hints[question] = [o.hint for o in options]
        self.choices[question] = [o.value for o in options]
        answer = self._answer(question, default)
        assert answer in [o.value for o in options]
        return answer

    def pick(self, question: str, options: Sequence[Option[Any]], picked: Sequence[Any]) -> Any:  # noqa: ANN401
        chosen = self._answer(question, picked)
        return [o.value for o in options if o.value in chosen]

    def number(self, question: str, default: int) -> int:
        return self._answer(question, default)

    def text(self, question: str, default: str, problem: Callable[[str], str]) -> str:
        while problem(typed := self._answer(question, default)):
            self.refused.append(typed)
        return typed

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
def machine(monkeypatch: pytest.MonkeyPatch, home: Path) -> dict[str, str | None]:  # noqa: ARG001 - after `home`'s own Docker
    """Stand in for the machine: what `docker info` and `git lfs` answer, and the commands it has."""
    has: dict[str, str | None] = {"docker": ROOTLESS, "git": "git-lfs/3", "claude": "/bin/claude"}
    monkeypatch.setattr(machine_size, "RUN", lambda argv: has[argv[0]])
    monkeypatch.setattr(machine_size, "LINUX", True)
    monkeypatch.setattr(harness_setup, "find", has.get)
    monkeypatch.setattr(harness_setup, "RUN", lambda *_a: 0)
    return has


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record the commands run in the person's terminal, and run none."""
    commands: list[list[str]] = []
    monkeypatch.setattr(harness_setup, "RUN", lambda argv: commands.append(list(argv)) or 0)
    return commands


def _run(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result.output
