"""LocalRunner against a local bare repository standing in for GitHub."""

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fact.core.live_sessions import LiveRecord, relay_record, write_record
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import ExecExit, ExecLine, LocalRunner, RunnerError
from fact.worker.runners.process import UnsafeBatchArgumentError, resolve

FULL_NAME = "acme/widget"
TIMEOUT_SLACK = 30


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _git("config", "user.name", "seed", cwd=seed)
    _git("config", "user.email", "seed@example.com", cwd=seed)
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


@pytest.fixture
def runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


def _spec(run_id: str = "run-1", branch: str = "fact/gh-106") -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=branch, role="library")
    return WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#106", repos=[repo])


async def _collect(stream) -> tuple[list[str], ExecExit]:  # noqa: ANN001
    items = [i async for i in stream]
    assert isinstance(items[-1], ExecExit)
    return [i.text for i in items if isinstance(i, ExecLine)], items[-1]


async def test_fresh_branch_from_default(runner: LocalRunner, settings: Settings) -> None:
    handle = await runner.prepare(_spec())

    worktree = Path(handle.repos[FULL_NAME])
    assert worktree == settings.workspaces_dir / "run-1" / "widget"
    assert (worktree / "README.md").read_text(encoding="utf-8") == "hello\n"
    assert _git("branch", "--show-current", cwd=worktree) == "fact/gh-106"
    assert _git("config", "user.name", cwd=worktree) == "fact"
    workspace_md = (Path(handle.root) / "WORKSPACE.md").read_text(encoding="utf-8")
    assert "acme/widget" in workspace_md
    assert "library" in workspace_md
    assert "fact/gh-106" in workspace_md
    await runner.teardown(handle)


async def test_resumes_branch_that_exists_remotely(runner: LocalRunner, remote: Path, tmp_path: Path) -> None:
    pusher = tmp_path / "pusher"
    _git("clone", str(remote), str(pusher), cwd=tmp_path)
    _git("config", "user.name", "p", cwd=pusher)
    _git("config", "user.email", "p@example.com", cwd=pusher)
    _git("checkout", "-b", "fact/gh-106", cwd=pusher)
    (pusher / "work.txt").write_text("in progress\n", encoding="utf-8")
    _git("add", ".", cwd=pusher)
    _git("commit", "-m", "wip", cwd=pusher)
    _git("push", "origin", "fact/gh-106", cwd=pusher)

    handle = await runner.prepare(_spec())

    assert (Path(handle.repos[FULL_NAME]) / "work.txt").read_text(encoding="utf-8") == "in progress\n"
    await runner.teardown(handle)


async def test_a_shallow_workspace_holds_only_the_tips_and_resumes_the_task_branch(
    runner: LocalRunner, remote: Path, tmp_path: Path
) -> None:
    pusher = tmp_path / "pusher"
    _git("clone", str(remote), str(pusher), cwd=tmp_path)
    _git("config", "user.name", "p", cwd=pusher)
    _git("config", "user.email", "p@example.com", cwd=pusher)
    _git("commit", "--allow-empty", "-m", "second", cwd=pusher)
    _git("push", "origin", "HEAD:main", cwd=pusher)
    _git("checkout", "-b", "fact/gh-106", cwd=pusher)
    _git("commit", "--allow-empty", "-m", "wip", cwd=pusher)
    _git("push", "origin", "fact/gh-106", cwd=pusher)

    handle = await runner.prepare(_spec().model_copy(update={"shallow": True}))

    clone = Path(handle.repos[FULL_NAME])
    assert _git("rev-parse", "--is-shallow-repository", cwd=clone) == "true"
    assert _git("log", "--format=%s", cwd=clone) == "wip"  # resumed, its history cut at the tip
    assert "--skip" in _git("config", "--local", "filter.lfs.smudge", cwd=clone)  # LFS files stay pointers
    await runner.teardown(handle)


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


async def test_teardown_removes_the_workspace(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())

    await runner.teardown(handle)
    await runner.teardown(handle)  # safe twice

    assert not Path(handle.root).exists()  # noqa: ASYNC240


_RELAY = """
import json, socket, sys
from fact.core.live_sessions import stopped_line
with socket.create_server(("127.0.0.1", 0)) as server:
    print(server.getsockname()[1], flush=True)
    while True:
        conn, _ = server.accept()
        with conn:
            request = json.loads(conn.makefile().readline())
            if request == {"token": sys.argv[1], "stop": True}:
                conn.sendall(stopped_line())
                break
"""


async def test_teardown_stops_the_live_sessions_the_workspace_records(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())
    root = Path(handle.root)
    relay = await asyncio.create_subprocess_exec(sys.executable, "-c", _RELAY, "tok", stdout=asyncio.subprocess.PIPE)
    assert relay.stdout is not None
    port = int(await asyncio.wait_for(relay.stdout.readline(), 10))
    record = LiveRecord(pid=relay.pid, port=port, token="tok", fingerprint="f", started_at=time.time())  # noqa: S106
    write_record(relay_record(root, relay.pid), record)
    # a record that outlived its relay (a reboot, the OOM killer), its pid now another process's
    bystander = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)  # noqa: ASYNC220
    with socket.socket() as refusing:
        refusing.bind(("127.0.0.1", 0))  # bound, never listening: a connection is refused
        stale = record.model_copy(update={"pid": bystander.pid, "port": refusing.getsockname()[1]})
        write_record(relay_record(root, bystander.pid), stale)

        await runner.teardown(handle)

    try:
        assert await asyncio.wait_for(relay.wait(), 10) == 0  # it was asked, and stopped
        assert bystander.poll() is None  # never killed by the pid a record names
        assert not root.exists()  # noqa: ASYNC240
    finally:
        bystander.kill()
        bystander.wait()


async def test_env_is_inherited(runner: LocalRunner, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FACT_ENV_TEST", "inherited")
    handle = await runner.prepare(_spec())

    lines, _ = await _collect(
        runner.exec(handle, [sys.executable, "-c", "import os; print(os.environ.get('FACT_ENV_TEST'))"])
    )

    assert lines == ["inherited"]  # a local machine is trusted; containers isolate
    await runner.teardown(handle)


@pytest.mark.parametrize("run_id", ["..", "../x", "a/b", ""])
async def test_rejects_unsafe_run_id(runner: LocalRunner, run_id: str) -> None:
    with pytest.raises(RunnerError):
        await runner.prepare(_spec(run_id=run_id))


@pytest.mark.parametrize(("full_name", "branch"), [("acme/..", "b"), ("a/b/c", "b"), (FULL_NAME, "--orphan")])
async def test_rejects_unsafe_repo_or_branch(runner: LocalRunner, full_name: str, branch: str) -> None:
    repo = RepoCheckout(full_name=full_name, default_branch="main", branch=branch)
    with pytest.raises(RunnerError):
        await runner.prepare(WorkspaceSpec(run_id="run-x", task_key="task:x", repos=[repo]))


async def test_timeout_when_stdout_closes_but_process_lives(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())
    code = "import os,time; os.close(1); time.sleep(600)"

    _, done = await _collect(runner.exec(handle, [sys.executable, "-c", code], timeout=1))

    assert done.timed_out
    await runner.teardown(handle)


async def test_multi_repo_workspace(runner: LocalRunner) -> None:
    repos = [RepoCheckout(full_name=n, default_branch="main", branch="fact/t") for n in (FULL_NAME, "acme/other")]
    handle = await runner.prepare(WorkspaceSpec(run_id="run-m", task_key="task:m", repos=repos))

    assert sorted(Path(p).name for p in handle.repos.values()) == ["other", "widget"]
    await runner.teardown(handle)


async def test_agent_can_commit_in_the_clone(runner: LocalRunner) -> None:
    handle = await runner.prepare(_spec())
    worktree = Path(handle.repos[FULL_NAME])
    (worktree / "new.txt").write_text("x\n", encoding="utf-8")
    _git("add", ".", cwd=worktree)
    _git("commit", "-m", "agent work", cwd=worktree)
    assert _git("log", "-1", "--format=%an", cwd=worktree) == "fact"
    await runner.teardown(handle)


async def test_refuses_workspace_inside_running_factory(settings: Settings, remote: Path) -> None:
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri(), factory_root=settings.data_dir)

    with pytest.raises(RunnerError, match="factory checkout"):
        await runner.prepare(_spec())
    assert not settings.workspaces_dir.exists()


class _PinnedOverWorkspaces(Settings):
    @property
    def pinned_dir(self) -> Path:
        return self.data_dir


async def test_refuses_workspace_inside_pinned_dir(settings: Settings, remote: Path) -> None:
    pinned_settings = _PinnedOverWorkspaces(data_dir=settings.data_dir)
    runner = LocalRunner(pinned_settings, remote_url=lambda _name: remote.as_uri())

    with pytest.raises(RunnerError, match="pinned_dir"):
        await runner.prepare(_spec())
    assert not settings.workspaces_dir.exists()


async def test_two_runs_of_one_repository_share_no_git_state(runner: LocalRunner) -> None:
    first = await runner.prepare(_spec(run_id="run-a"))
    second = await runner.prepare(_spec(run_id="run-b", branch="fact/gh-107"))
    hook = Path(first.repos[FULL_NAME]) / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")  # as `pre-commit install` in run-a's setup

    assert not (Path(second.repos[FULL_NAME]) / ".git" / "hooks" / "pre-commit").exists()
    for handle in (first, second):
        await runner.teardown(handle)


async def test_a_half_made_workspace_is_cloned_again(runner: LocalRunner, settings: Settings) -> None:
    half = settings.workspaces_dir / "run-a" / "widget"  # an attempt that crashed mid-clone, before WORKSPACE.md
    half.mkdir(parents=True)
    (half / "junk.txt").write_text("partial\n", encoding="utf-8")

    handle = await runner.prepare(_spec(run_id="run-a"))

    clone = Path(handle.repos[FULL_NAME])
    assert not (clone / "junk.txt").exists()
    assert (clone / "README.md").read_text(encoding="utf-8") == "hello\n"
    await runner.teardown(handle)


async def test_a_workspace_left_behind_keeps_its_unpushed_commits(runner: LocalRunner) -> None:
    left = await runner.prepare(_spec(run_id="run-a"))  # a failed run's workspace, left on disk
    clone = Path(left.repos[FULL_NAME])
    (clone / "local.txt").write_text("not pushed\n", encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("commit", "-m", "local work", cwd=clone)
    head = _git("rev-parse", "HEAD", cwd=clone)

    other = await runner.prepare(_spec(run_id="run-b"))  # the task's next run, on the same branch

    assert other.branches[FULL_NAME] == "fact/gh-106"
    assert not (Path(other.repos[FULL_NAME]) / "local.txt").exists()  # it starts from the remote
    assert _git("rev-parse", "HEAD", cwd=clone) == head
    for handle in (left, other):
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
