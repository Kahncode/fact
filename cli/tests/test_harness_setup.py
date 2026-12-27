"""The installers and sign-ins `fact runner join` and `configure` run (`fact.cli.harness_setup`), as real processes."""

import sys
from pathlib import Path

import pytest
from fact.cli import harness_setup


def test_a_program_runs_in_the_users_home_and_not_the_folder_the_person_is_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After `su`, the account may not read that folder, and an installer that calls `find` then failed."""
    home, elsewhere, seen = tmp_path / "home é", tmp_path / "else where", tmp_path / "seen"
    home.mkdir()
    elsewhere.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(elsewhere)
    code = "import os, sys, pathlib; pathlib.Path(sys.argv[1]).write_text(os.getcwd(), encoding='utf-8')"

    assert harness_setup.RUN([sys.executable, "-c", code, str(seen)]) == 0

    assert Path(seen.read_text(encoding="utf-8")).samefile(home)
