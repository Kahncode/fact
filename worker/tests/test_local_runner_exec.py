"""LocalRunner running commands in a workspace: output, exit code and env, timeouts, and how a bare name is found."""

# ruff: noqa: F811 - the tests take the fixtures imported from local_runner_env by name
import asyncio
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from exec_stop import collect_stopping_after
from fact.worker.runners import ExecExit, ExecLine, LocalRunner, RunnerError, process
from fact.worker.runners.process import UnsafeBatchArgumentError, resolve
from local_runner_env import (
    _collect,
    _spec,
    remote,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
)

TIMEOUT_SLACK = 30


async def test_exec_streams_output_and_exit_code(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())
    code = "import os,sys; print('hi', flush=True); print('err', file=sys.stderr, flush=True); print(os.environ.get('FACT_X')); sys.exit(3)"

    lines, done = await _collect(runner.exec(handle, [sys.executable, "-c", code], cwd="widget", env={"FACT_X": "1"}))

    assert lines == ["hi", "err", "1"]
    assert done == ExecExit(exit_code=3, timed_out=False)
    await runner.teardown(handle)


async def test_exec_rejects_cwd_outside_workspace(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())

    with pytest.raises(RunnerError):
        runner.exec(handle, [sys.executable, "-c", "pass"], cwd="..")
    await runner.teardown(handle)


_SPAWN_CHILD = """
import subprocess, sys
child = "import time,pathlib\\nwhile True:\\n    pathlib.Path('beat').write_text(str(time.time()))\\n    time.sleep(0.05)"
subprocess.Popen([sys.executable, "-c", child])
print("started", flush=True)
import time
time.sleep(600)
"""


def _beat(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def test_timeout_kills_whole_process_tree(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())
    beat = Path(handle.root) / "beat"

    start = time.monotonic()
    lines, done = await _collect(runner.exec(handle, [sys.executable, "-c", _SPAWN_CHILD], timeout=1.5))

    assert time.monotonic() - start < TIMEOUT_SLACK
    assert done.timed_out
    assert done.exit_code == -1
    assert lines == ["started"]
    assert beat.exists(), "child never ran"
    before = _beat(beat)
    await asyncio.sleep(0.3)
    assert _beat(beat) == before, "child survived the timeout"
    await runner.teardown(handle)


# it waits for the signal rather than handling it: a handler that prints fails when the signal comes while the first
# `print` is still returning (a reentrant write to stdout)
_STOPS_CLEANLY = """
import signal
signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
print("started", flush=True)
signal.sigwait({signal.SIGTERM})
print("result written", flush=True)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="Ctrl-Break needs a console, which a test run may not have")
async def test_with_a_grace_a_command_is_asked_to_stop_and_its_last_output_read(
    runner: LocalRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    handle = await runner.prepare(_spec())

    stream = runner.exec(handle, [sys.executable, "-c", _STOPS_CLEANLY], timeout=0.001, grace=TIMEOUT_SLACK)
    lines, done = await collect_stopping_after(monkeypatch, "started", stream)

    assert lines == ["started", "result written"]
    assert done.timed_out
    await runner.teardown(handle)


async def test_what_a_command_killed_at_its_timeout_had_written_is_read(
    runner: LocalRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 0.0
    monkeypatch.setattr(process, "time", SimpleNamespace(monotonic=lambda: now))
    handle = await runner.prepare(_spec())
    code = "import time; print('halfway\\nlast words', flush=True); time.sleep(600)"

    items = []
    async for item in runner.exec(handle, [sys.executable, "-c", code], timeout=TIMEOUT_SLACK):
        items.append(item)
        now = max(now, TIMEOUT_SLACK)  # the time is up while the first line is handled, the second not read yet

    assert items == [ExecLine("halfway"), ExecLine("last words"), ExecExit(exit_code=-1, timed_out=True)]
    await runner.teardown(handle)


async def test_env_is_inherited(runner: LocalRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_ENV_TEST", "inherited")
    handle = await runner.prepare(_spec())

    lines, _ = await _collect(
        runner.exec(handle, [sys.executable, "-c", "import os; print(os.environ.get('FACT_ENV_TEST'))"])
    )

    assert lines == ["inherited"]  # a local machine is trusted; containers isolate
    await runner.teardown(handle)


async def test_timeout_when_stdout_closes_but_process_lives(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())
    code = "import os,time; os.close(1); time.sleep(600)"

    _, done = await _collect(runner.exec(handle, [sys.executable, "-c", code], timeout=1))

    assert done.timed_out
    await runner.teardown(handle)


@pytest.mark.skipif(sys.platform != "win32", reason="CreateProcess adds only .exe to a bare name on Windows")
async def test_runs_a_cmd_shim_found_on_the_commands_path(runner: LocalRunner, tmp_path: Path) -> None:
    bin_dir = tmp_path / "shims"
    bin_dir.mkdir()
    (bin_dir / "fact-shim.cmd").write_text("@echo shim %1\r\n", encoding="utf-8")
    handle = await runner.prepare(_spec())

    lines, done = await _collect(runner.exec(handle, ["fact-shim", "ran"], env={"PATH": str(bin_dir)}))

    assert lines == ["shim ran"]  # bin_dir is on the step's PATH only, not the worker's
    assert done.exit_code == 0
    await runner.teardown(handle)


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows runs a .cmd through cmd.exe")
async def test_a_cmd_shim_refuses_an_argument_cmd_exe_would_reparse(runner: LocalRunner, tmp_path: Path) -> None:
    bin_dir = tmp_path / "shims"
    bin_dir.mkdir()
    (bin_dir / "fact-shim.cmd").write_text("@echo shim %1\r\n", encoding="utf-8")
    handle = await runner.prepare(_spec())

    with pytest.raises(UnsafeBatchArgumentError):  # an OSError: a shell step then exits 127
        await _collect(runner.exec(handle, ["fact-shim", "a&calc"], env={"PATH": str(bin_dir)}))
    await runner.teardown(handle)


def _tool(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    tool = folder / ("fact-tool.cmd" if sys.platform == "win32" else "fact-tool")
    tool.write_text("", encoding="utf-8")
    tool.chmod(0o755)
    return tool


def test_a_bare_name_is_looked_up_on_the_commands_path_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tool = _tool(tmp_path / "bin")
    cwd = tmp_path / "cwd"
    local = _tool(cwd / "node_modules" / ".bin")
    _tool(tmp_path / "worker")
    monkeypatch.chdir(tmp_path / "worker")  # the worker's own folder is never searched

    assert Path(resolve("fact-tool", {"PATH": str(tmp_path / "bin")}, cwd)) == tool
    # a relative entry is the command's folder's, and wins over a later absolute one
    path = f"node_modules{os.sep}.bin{os.pathsep}{tmp_path / 'bin'}"
    assert Path(resolve("fact-tool", {"PATH": path}, cwd)) == local
    assert resolve("fact-tool", {"PATH": str(tmp_path / "empty")}, cwd) == "fact-tool"  # the OS error names it
    assert resolve("./fact-tool", {"PATH": str(tmp_path / "bin")}, cwd) == "./fact-tool"
