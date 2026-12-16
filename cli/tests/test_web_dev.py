import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import psutil
import pytest
import typer
from fact.cli import web_dev
from fact.cli.use import PinError
from fact.core.process_records import process_alive

WAIT_S = 10.0
SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


def test_the_ui_dev_server_needs_pnpm(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def missing() -> str:
        raise PinError(web_dev.PNPM_MISSING)

    monkeypatch.setattr(web_dev, "find_pnpm", missing)

    with pytest.raises(typer.Exit):
        web_dev.installed_or_exit(Path("web"))
    assert "`pnpm` is not on PATH" in capsys.readouterr().err


def test_the_ui_dev_server_exits_when_the_install_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(web_dev, "find_pnpm", lambda: "pnpm")

    def fail(_web: Path, _pnpm: str) -> None:
        msg = "ERR_PNPM_OUTDATED_LOCKFILE"
        raise PinError(msg)

    monkeypatch.setattr(web_dev, "install_web", fail)

    with pytest.raises(typer.Exit):
        web_dev.installed_or_exit(Path("web"))
    assert "ERR_PNPM_OUTDATED_LOCKFILE" in capsys.readouterr().err


def test_the_child_and_what_it_started_end_with_the_block() -> None:
    parent = [sys.executable, "-c", f"import subprocess; subprocess.run({SLEEPER!r})"]

    with web_dev.attached(parent, dict(os.environ)) as popen:
        proc = psutil.Process(popen.pid)
        deadline = time.monotonic() + WAIT_S
        while not proc.children() and time.monotonic() < deadline:  # the grandchild starts without telling us
            time.sleep(0.05)
        tree = [proc, *proc.children(recursive=True)]
        assert len(tree) > 1

    assert not any(process_alive(p) for p in tree)  # the block's end waited for the tree's


@pytest.mark.skipif(sys.platform != "win32", reason="the kill-on-close job object is Windows only")
def test_the_child_dies_when_the_process_that_started_it_is_killed() -> None:
    holder = textwrap.dedent(f"""
        import os, sys, time
        from fact.cli.web_dev import attached
        with attached({SLEEPER!r}, dict(os.environ)) as popen:
            print(popen.pid, flush=True)
            time.sleep(60)
        """)
    with subprocess.Popen([sys.executable, "-c", holder], stdout=subprocess.PIPE, text=True) as started:  # noqa: S603
        try:
            assert started.stdout is not None
            child = psutil.Process(int(started.stdout.readline()))
            started.kill()  # no cleanup runs: only the job object can end the child
            started.wait(timeout=WAIT_S)
            psutil.wait_procs([child], timeout=WAIT_S)  # Windows ends it once the job's last handle closed
            assert not process_alive(child)
        finally:
            started.kill()
            started.wait(timeout=WAIT_S)
