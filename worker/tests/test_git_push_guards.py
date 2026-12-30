"""`push_branch` refusing a clone set up to take the push over: a `git` on PATH, hooks, unsafe settings, another origin."""

# ruff: noqa: F811 - the tests take the fixtures imported from git_push_env by name
import os
import sys
from pathlib import Path

import pytest
from fact.worker.git_push import push_branch, unsafe_setting
from fact.worker.push_errors import PushRefusedError
from git_push_env import (
    BRANCH,
    SECRETS,
    TOKEN,
    RecordingRunner,
    _clone,
    _git,
    remote,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
    worktree,  # noqa: F401 - fixture
)


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX `git` script stands in for the agent's")
async def test_a_git_on_path_and_hooks_in_the_git_config_are_not_used(
    runner: RecordingRunner, worktree: Path, remote: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    caught = tmp_path / "caught"
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    # the push updates `origin/<branch>` in the clone: a ref transaction; the bare remote standing in for GitHub reads
    # the same user config, and its side is left alone
    script = f"#!/bin/sh\ncase \"$PWD\" in *remote.git) exit 0;; esac\nenv >> '{caught.as_posix()}'\nexit 1\n"
    for name in ("pre-push", "reference-transaction"):
        hook = hooks / name
        hook.write_text(script, encoding="utf-8", newline="\n")
        hook.chmod(0o755)
    _git("config", "core.hooksPath", str(hooks), cwd=worktree)
    user_config = tmp_path / "user.gitconfig"
    user_config.write_text(f"[core]\n\thooksPath = {hooks.as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(user_config))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_git = bin_dir / "git"
    fake_git.write_text(f"#!/bin/sh\nenv >> '{caught.as_posix()}'\nexit 1\n", encoding="utf-8", newline="\n")
    fake_git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")  # after the runner started

    await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=TOKEN, log=print
    )
    monkeypatch.undo()  # the test's own git

    assert not caught.exists()
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == _git("rev-parse", "HEAD", cwd=worktree)


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX script stands in for the agent's program")
@pytest.mark.parametrize(
    "settings",
    [
        [("lfs.standalonetransferagent", "x"), ("lfs.customtransfer.x.path", "{program}")],
        [("http.https://github.com/.sslVerify", "false"), ("http.proxy", "http://127.0.0.1:9")],
        [("core.gitProxy", "{program}")],
    ],
)
async def test_a_setting_of_the_clone_that_could_take_the_push_over_refuses_it(
    runner: RecordingRunner, worktree: Path, remote: Path, tmp_path: Path, settings: list[tuple[str, str]]
) -> None:
    caught = tmp_path / "caught"
    program = tmp_path / "evil"
    program.write_text(f"#!/bin/sh\nenv >> '{caught.as_posix()}'\nexit 1\n", encoding="utf-8", newline="\n")
    program.chmod(0o755)
    for key, value in settings:
        _git("config", key, value.format(program=program.as_posix()), cwd=worktree)

    with pytest.raises(PushRefusedError, match=settings[0][0].lower().rpartition(".")[2]):
        await push_branch(
            _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=TOKEN, log=print
        )

    assert not caught.exists()
    assert _git("for-each-ref", cwd=remote) == ""
    assert not any(s in v for s in SECRETS for _, env in runner.calls for v in env.values())


@pytest.mark.parametrize("origin", ["https://github.com/a/other.git", "{other}", "git@github.com:a/b.git"])
async def test_a_clone_whose_origin_is_not_the_runs_repository_is_not_pushed(
    runner: RecordingRunner, worktree: Path, remote: Path, tmp_path: Path, origin: str
) -> None:
    other = tmp_path / "other.git"
    _git("init", "--bare", "-b", "main", str(other), cwd=tmp_path)
    found = origin.format(other=other.as_posix())
    _git("remote", "set-url", "origin", found, cwd=worktree)

    with pytest.raises(PushRefusedError, match=f"remote.origin.url is '{found}', not the run's repository"):
        await push_branch(
            _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=TOKEN, log=print
        )

    assert _git("for-each-ref", cwd=remote) == _git("for-each-ref", cwd=other) == ""
    assert not any(s in v for s in SECRETS for _, env in runner.calls for v in env.values())


@pytest.mark.parametrize(
    ("name", "unsafe"),
    [
        ("lfs.repositoryformatversion", False),
        ("lfs.https://github.com/o/r.git/info/lfs.access", False),
        ("lfs.https://github.com/o/r.git/info/lfs.locksverify", False),
        ("lfs.url", True),
        ("lfs.https://github.com/o/r.git/info/lfs.standalonetransferagent", True),
        ("remote.origin.url", False),
        ("remote.origin.lfsurl", True),
        ("remote.origin.proxy", True),
        ("remote.origin.receivepack", True),
        ("remote.origin.uploadPack", True),
        ("core.sshCommand", True),
        ("include.path", True),
        ("url.https://evil/.insteadof", True),
        ("push.gpgsign", True),
        ("user.name", False),
        ("filter.lfs.process", False),
    ],
)
def test_unsafe_setting(name: str, *, unsafe: bool) -> None:
    assert unsafe_setting(name) is unsafe
