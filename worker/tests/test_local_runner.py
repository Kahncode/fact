"""LocalRunner against a local bare repository standing in for GitHub."""

# ruff: noqa: F811 - the tests take the fixtures imported from local_runner_env by name
import asyncio
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fact.core.live_sessions import LiveRecord, relay_record, write_record
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import LocalRunner, RunnerError
from local_runner_env import (
    FULL_NAME,
    _git,
    _spec,
    remote,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
)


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
        bystander.communicate(timeout=10)  # its end, and its stdin closed
        if relay.returncode is None:  # the teardown failed: never leave it running
            relay.kill()
            await asyncio.wait_for(relay.wait(), 10)


@pytest.mark.parametrize("run_id", ["..", "../x", "a/b", ""])
async def test_rejects_unsafe_run_id(runner: LocalRunner, run_id: str) -> None:
    with pytest.raises(RunnerError):
        await runner.prepare(_spec(run_id=run_id))


@pytest.mark.parametrize(("full_name", "branch"), [("acme/..", "b"), ("a/b/c", "b"), (FULL_NAME, "--orphan")])
async def test_rejects_unsafe_repo_or_branch(runner: LocalRunner, full_name: str, branch: str) -> None:
    repo = RepoCheckout(full_name=full_name, default_branch="main", branch=branch)
    with pytest.raises(RunnerError):
        await runner.prepare(WorkspaceSpec(run_id="run-x", task_key="task:x", repos=[repo]))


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
