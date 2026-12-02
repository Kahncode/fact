"""`fact dev`'s own lines are kept in `<data_dir>/run/fact-dev.log`, so a breaking upgrade can be read afterwards."""

from pathlib import Path

import pytest
from fact.cli.console import fact_logger


def test_a_line_goes_to_the_console_and_to_the_file_with_its_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "run" / "fact-dev.log"
    log = fact_logger("fact", 4, path)
    log("scheduler off; stopping 2 open runs: a, b")
    log("breaking upgrade to abc done")
    assert capsys.readouterr().out == (
        "fact | scheduler off; stopping 2 open runs: a, b\nfact | breaking upgrade to abc done\n"
    )
    first, second = path.read_text(encoding="utf-8").splitlines()
    assert first.endswith("Z scheduler off; stopping 2 open runs: a, b") or "+00:00 scheduler off" in first
    assert second.endswith("breaking upgrade to abc done")


def test_a_log_that_cannot_be_written_does_not_stop_the_console(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "run"
    blocker.write_text("a file where the folder should be", encoding="utf-8")
    fact_logger("fact", 4, blocker / "fact-dev.log")("still said")
    assert capsys.readouterr().out == "fact | still said\n"
