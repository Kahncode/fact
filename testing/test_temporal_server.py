"""Which Temporal server the shared helpers start, and that it ends with the test process, however that ends."""

import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest
import server_guard
import temporal_cli
import temporal_server
import temporal_test_server
from temporalio.testing import WorkflowEnvironment

TESTING = Path(__file__).resolve().parent


@pytest.fixture
def clis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Where each CLI would be, none of them there yet: the image's, the one in `.tools/`, the one on PATH."""
    on_path = tmp_path / "bin" / ("temporal.exe" if os.name == "nt" else "temporal")
    monkeypatch.setattr(temporal_server, "DEV_SERVER", tmp_path / "opt" / "temporal")
    monkeypatch.setattr(temporal_server, "TOOLS", tmp_path / "tools")
    monkeypatch.setenv("PATH", str(on_path.parent))
    return {
        "image": temporal_server.DEV_SERVER,
        "tools": temporal_cli.installed_path(temporal_server.TOOLS),
        "path": on_path,
    }


def test_the_dev_server_is_the_images_else_the_pinned_one_else_the_one_on_path(clis: dict[str, Path]) -> None:
    for place in ("path", "tools", "image"):  # each wins over the ones before it
        clis[place].parent.mkdir(parents=True)
        clis[place].write_bytes(b"")
        clis[place].chmod(0o755)
        assert Path(temporal_server.dev_server()) == clis[place]


async def test_without_a_cli_a_test_fails_saying_how_to_install_it(
    clis: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not any(path.exists() for path in clis.values())
    monkeypatch.setattr(WorkflowEnvironment, "start_local", None)  # never reached: it would download one
    with pytest.raises(RuntimeError, match=r"scripts/install_tools\.py \.tools"):
        await temporal_server.start_local()


def test_the_time_skipping_server_is_the_images_else_the_pinned_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(temporal_server, "TEST_SERVER", tmp_path / "opt" / "temporal-test-server")
    monkeypatch.setattr(temporal_server, "TOOLS", tmp_path / "tools")
    for place in (temporal_test_server.installed_path(temporal_server.TOOLS), temporal_server.TEST_SERVER):
        place.parent.mkdir(parents=True)
        place.write_bytes(b"")
        assert Path(temporal_server.test_server()) == place


async def test_without_a_time_skipping_server_a_test_fails_saying_how_to_install_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(temporal_server, "TEST_SERVER", tmp_path / "opt" / "temporal-test-server")
    monkeypatch.setattr(temporal_server, "TOOLS", tmp_path / "tools")
    monkeypatch.setattr(WorkflowEnvironment, "start_time_skipping", None)  # never reached: it would download one
    with pytest.raises(RuntimeError, match=r"scripts/install_tools\.py \.tools"):
        await temporal_server.start_time_skipping()


# A test process that started a server and then hangs; it prints `pids`, its own and the server's.
REAL_SERVER = """
import asyncio, os, psutil, temporal_server

async def main():
    env = await temporal_server.start_local()
    server = env.client.service_client.config.target_host.rsplit(":", 1)[1]
    print("pids", os.getpid(), *(p.pid for p in psutil.Process().children(recursive=True) if server in p.cmdline()), flush=True)
    await asyncio.Event().wait()

asyncio.run(main())
"""
# The same behind a shim, as scoop's `temporal` is: what is started only starts the server and waits for it.
SHIM = """
import os, subprocess, sys, psutil, server_guard

wait = "import time; print('up', flush=True); time.sleep(300)"
shim = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {wait!r}, 'the-server'])"
with server_guard.guarding_new_children():
    started = subprocess.Popen([sys.executable, "-c", shim], stdout=subprocess.PIPE)
    started.stdout.readline()
print("pids", os.getpid(), *(p.pid for p in psutil.Process(started.pid).children(recursive=True) if "the-server" in p.cmdline()), flush=True)
started.wait()
"""


@pytest.mark.parametrize("source", [REAL_SERVER, SHIM], ids=["dev-server", "behind-a-shim"])
def test_a_killed_test_process_leaves_no_server_running(source: str) -> None:
    env = {**os.environ, "PYTHONPATH": str(TESTING)}
    argv = [sys.executable, "-c", source]
    with subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, text=True) as run:  # noqa: S603 - this file's source
        assert run.stdout is not None
        line = next(line for line in run.stdout if line.startswith("pids"))  # after the dev server's own lines
        test_process, *servers = [psutil.Process(int(pid)) for pid in line.split()[1:]]
        assert servers
        test_process.kill()
    _, alive = psutil.wait_procs(servers, timeout=20)
    assert alive == []


def test_a_process_the_system_refuses_to_kill_at_first_is_killed_with_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kill, refusals = psutil.Process.kill, [True]

    def refused_once(process: psutil.Process) -> None:
        if refusals and refusals.pop():
            raise psutil.AccessDenied(process.pid)
        kill(process)

    monkeypatch.setattr(psutil.Process, "kill", refused_once)
    sleeper = [sys.executable, "-c", "import time; time.sleep(300)"]
    with subprocess.Popen(sleeper) as first, subprocess.Popen(sleeper) as second:  # noqa: S603 - this interpreter
        assert server_guard.end([psutil.Process(first.pid), psutil.Process(second.pid)]) == []


def test_the_sandbox_image_holds_the_pinned_servers() -> None:
    """Its Dockerfile cannot import the pins: the image's whole build context is its own folder."""
    dockerfile = (TESTING.parent / ".fact" / "sandboxes" / "python" / "Dockerfile").read_text(encoding="utf-8")
    assert f"ARG TEMPORAL_CLI_VERSION={temporal_cli.VERSION}\n" in dockerfile
    assert f"ARG TEMPORAL_TEST_SERVER_VERSION={temporal_test_server.VERSION}\n" in dockerfile
