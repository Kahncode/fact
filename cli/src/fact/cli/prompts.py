"""Questions asked in the terminal (`fact runner join`, `configure`, `fact dev`): arrow keys, checkboxes and hidden input."""

import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import questionary
import typer


@dataclass(frozen=True)
class Option[T]:
    """One answer to choose: its value, its name, and what it means."""

    value: T
    name: str
    hint: str = ""

    @property
    def title(self) -> str:
        return f"{self.name}  ({self.hint})" if self.hint else self.name


class Prompts(Protocol):
    """What setup asks with; tests answer in its place. Ctrl-C raises `KeyboardInterrupt`."""

    def say(self, line: str) -> None: ...

    def select[T](self, question: str, options: Sequence[Option[T]], default: T) -> T: ...

    def pick[T](self, question: str, options: Sequence[Option[T]], picked: Sequence[T]) -> list[T]:
        """Return the options ticked, in order: `picked` are at first."""
        ...

    def number(self, question: str, default: int) -> int: ...

    def text(self, question: str, default: str, problem: Callable[[str], str]) -> str:
        """Return what is typed, `default` there to edit; `problem` says what is wrong with it, "" when nothing is."""
        ...

    def confirm(self, question: str, *, default: bool = True) -> bool: ...

    def secret(self, question: str, problem: Callable[[str], str]) -> str:
        """Return what is typed, hidden; `problem` says what is wrong with it, "" when nothing is."""
        ...


def _whole(text: str) -> bool | str:
    return (text.strip().isdigit() and int(text) >= 1) or "A whole number, 1 at least"


class TerminalPrompts:
    """The prompts of a person's terminal."""

    def say(self, line: str) -> None:
        typer.echo(line)

    def select[T](self, question: str, options: Sequence[Option[T]], default: T) -> T:
        choices = [questionary.Choice(o.title, value=o) for o in options]
        first = next((c for c, o in zip(choices, options, strict=True) if o.value == default), choices[0])
        chosen: Any = questionary.select(question, choices, default=first).unsafe_ask()
        return chosen.value

    def pick[T](self, question: str, options: Sequence[Option[T]], picked: Sequence[T]) -> list[T]:
        choices = [questionary.Choice(o.title, value=o, checked=o.value in picked) for o in options]
        chosen: Any = questionary.checkbox(question, choices).unsafe_ask()
        ticked = [o.value for o in chosen]
        return [o.value for o in options if o.value in ticked]

    def number(self, question: str, default: int) -> int:
        return int(questionary.text(question, default=str(default), validate=_whole).unsafe_ask())

    def text(self, question: str, default: str, problem: Callable[[str], str]) -> str:
        typed = questionary.text(question, default, validate=lambda text: problem(text.strip()) or True).unsafe_ask()
        return str(typed).strip()

    def confirm(self, question: str, *, default: bool = True) -> bool:
        return bool(questionary.confirm(question, default=default).unsafe_ask())

    def secret(self, question: str, problem: Callable[[str], str]) -> str:
        typed = questionary.password(question, validate=lambda text: problem(text.strip()) or True).unsafe_ask()
        return str(typed).strip()


def interactive() -> bool:
    """Whether a person is at this terminal: both ends are one."""
    return sys.stdin.isatty() and sys.stdout.isatty()
