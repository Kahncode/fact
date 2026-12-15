"""`fact dev` colours its children's lines on a terminal; their log files stay plain."""

import io
import logging
import re
import sys
from pathlib import Path

import pytest
from fact.cli.console import LogTail
from fact.cli.log_colors import use_colors
from fact.core.logging import configure_logging, get_logger

ANSI = re.compile(r"\x1b\[[0-9;]*m")


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture
def log_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a child's log as fact's own logging writes it to a file, with a line of another program's."""
    path = tmp_path / "api.log"
    with path.open("w", encoding="utf-8") as out, monkeypatch.context() as patched:
        patched.setattr(sys, "stdout", out)
        configure_logging("local")
        get_logger("fact.api").error("start_failed", project="acme", reason="no pool")
        logging.getLogger("uvicorn").info("listening")
        out.write("Temporal Server:      localhost:7233\n")
    return path


def _printed(path: Path, stdout: io.StringIO, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(sys, "stdout", stdout)
    tail = LogTail("api", 4, path, 0)
    tail.start()
    tail.finish()
    return stdout.getvalue()


def test_lines_are_colored_on_a_terminal_and_the_file_is_plain(log_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    written = log_file.read_text(encoding="utf-8")
    plain = "".join(f"api  | {line}\n" for line in written.splitlines())

    error, info, other = (printed := _printed(log_file, Terminal(), monkeypatch)).splitlines()

    assert ANSI.sub("", printed) == plain  # colours only: the text is the file's
    assert "\x1b[31merror" in error
    assert "\x1b[36mproject\x1b[0m=" in error
    assert "\x1b[32minfo" in info
    assert other == "api  | Temporal Server:      localhost:7233"
    assert "\x1b" not in written


@pytest.mark.parametrize(("stdout", "no_color"), [(io.StringIO, ""), (Terminal, "1")], ids=["piped", "NO_COLOR"])
def test_no_colors_when_piped_or_refused(
    log_file: Path, monkeypatch: pytest.MonkeyPatch, stdout: type[io.StringIO], no_color: str
) -> None:
    monkeypatch.setenv("NO_COLOR", no_color)
    assert "\x1b" not in _printed(log_file, stdout(), monkeypatch)


def test_an_empty_no_color_is_not_a_refusal() -> None:
    assert use_colors(Terminal(), {"NO_COLOR": ""})
