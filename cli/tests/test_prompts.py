"""The terminal's prompts, with the keys a person presses: what each gives back."""

from collections.abc import Callable

import pytest
from fact.cli.prompts import Option, TerminalPrompts
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

DOWN, ENTER, CTRL_C = "\x1b[B", "\r", "\x03"
OPTIONS = [Option("a", "A", "used by this project"), Option("b", "B"), Option("c", "C")]


def _pressing[T](keys: str, ask: Callable[[TerminalPrompts], T]) -> T:
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text(keys)
        return ask(TerminalPrompts())


def test_enter_takes_the_default() -> None:
    assert _pressing(ENTER, lambda p: p.select("?", OPTIONS, "b")) == "b"
    assert _pressing(ENTER, lambda p: p.number("?", 3)) == 3  # noqa: PLR2004


def test_a_locked_option_stays_ticked_beside_those_the_person_ticks() -> None:
    assert _pressing(" " + ENTER, lambda p: p.pick("?", OPTIONS, [], ["a"])) == ["a", "b"]
    assert _pressing(ENTER, lambda p: p.pick("?", OPTIONS, ["c"], ["a"])) == ["a", "c"]


def test_a_secret_with_a_problem_is_not_taken() -> None:
    def problem(value: str) -> str:
        return "" if value == "good" else "no"

    assert _pressing("goo" + ENTER + "d" + ENTER, lambda p: p.secret("?", problem)) == "good"


def test_ctrl_c_stops_the_setup() -> None:
    with pytest.raises(KeyboardInterrupt):
        _pressing(CTRL_C, lambda p: p.confirm("?"))
