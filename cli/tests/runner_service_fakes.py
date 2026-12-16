"""Fakes shared by the runner service tests: the OS commands (`RUN`), the runner home, and a unit's command read back."""

import re
from collections.abc import Sequence
from pathlib import Path

import pytest
from fact.cli import runner_service, runner_service_posix, runner_service_windows
from fact.cli.runner_service import Done

PYTHON = Path("/tools/fact-cli/bin/python")


class FakeOs:
    """Records each command; answers from `answers` by the command's first words, else success."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.answers: dict[tuple[str, ...], Done] = {}
        self.seen: dict[str, str] = {}  # a file's text at the moment a command read it

    def __call__(self, argv: Sequence[str]) -> Done:
        argv = list(argv)
        self.commands.append(argv)
        if "/XML" in argv:
            self.seen["xml"] = Path(argv[argv.index("/XML") + 1]).read_text(encoding="utf-16")
        for prefix, done in self.answers.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return done
        return Done(0)


@pytest.fixture
def os_commands(monkeypatch: pytest.MonkeyPatch) -> FakeOs:
    fake = FakeOs()
    monkeypatch.setattr(runner_service, "RUN", fake)
    monkeypatch.setattr(runner_service_posix, "RUN", fake)
    monkeypatch.setattr(runner_service_windows, "RUN", fake)
    return fake


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "runner home"


def service_argv(folder: Path) -> list[str]:
    return [str(PYTHON), "-m", "fact.cli.main", "runner", "--service-home", str(folder)]


_SYSTEMD_WORD = re.compile(r'"((?:[^"\\%]|\\[\\"]|%%)*)"')


def systemd_argv(unit: str) -> list[str]:
    """
    Read back a unit's `ExecStart=` as systemd splits it: quoted words, backslash escapes, `%%` for `%`.

    Strict: a backslash escapes only a backslash or a quote, and a lone backslash or `%` would be an escape or a specifier to systemd, so it fails here.
    """
    line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    args: list[str] = []
    rest = line.removeprefix("ExecStart=")
    while rest:
        word = _SYSTEMD_WORD.match(rest)
        assert word, f"not a quoted systemd word: {rest!r}"
        args.append(re.sub(r"\\(.)|%(%)", lambda m: m.group(1) or m.group(2), word.group(1)))
        rest = rest[word.end() :].removeprefix(" ")
    return args
