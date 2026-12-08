"""
`push_branch` through a real `LocalRunner` to a local bare remote: LFS first, no pre-push hook, the token in env only.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path

import pytest
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.git_push import (
    PushError,
    PushRefusedError,
    PushRejectedError,
    auth_header,
    push_branch,
    push_config,
    redactor,
    unsafe_setting,
)
from fact.worker.runners import ExecOutput, LocalRunner
from fact.worker.workspace_git import WorkspaceGit

TOKEN = "ghs_push_secret_123"  # noqa: S105 - fake
BRANCH = "fact/gh-111"
SECRETS = [TOKEN, auth_header(TOKEN).rpartition(" ")[2]]


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


def _has_lfs() -> bool:
    return shutil.which("git-lfs") is not None


class RecordingRunner(LocalRunner):
    """The local runner, recording each command's argv and the env its caller gave."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def exec(  # noqa: PLR0913 - the `Runner` protocol's
        self,
        handle: WorkspaceHandle,
        argv: Sequence[str],
        cwd: Path | str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        *,
        stdin: bytes | None = None,
        merge_stderr: bool = True,
    ) -> AsyncIterator[ExecOutput]:
        self.calls.append((list(argv), dict(env or {})))
        return super().exec(handle, argv, cwd, env, timeout, stdin=stdin, merge_stderr=merge_stderr)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    return bare


@pytest.fixture
def worktree(tmp_path: Path, remote: Path) -> Path:
    work = tmp_path / "work"
    _git("clone", remote.as_uri(), str(work), cwd=tmp_path)
    _git("config", "user.name", "t", cwd=work)
    _git("config", "user.email", "t@example.com", cwd=work)
    _git("config", "commit.gpgsign", "false", cwd=work)
    _git("checkout", "-b", BRANCH, cwd=work)
    (work / "a.txt").write_text("a\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-m", "work", cwd=work)
    return work


@pytest.fixture
def runner(settings: Settings) -> RecordingRunner:
    return RecordingRunner(settings)


def _clone(runner: LocalRunner, worktree: Path) -> WorkspaceGit:
    handle = WorkspaceHandle(run_id="r1", root=str(worktree.parent), task_queue="sandbox", repos={"a/b": str(worktree)})
    return WorkspaceGit(runner, handle, str(worktree))


async def test_push_to_bare_remote(runner: RecordingRunner, worktree: Path, remote: Path) -> None:
    lines: list[str] = []

    sha = await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=lines.append
    )

    assert sha == _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == _git("rev-parse", "HEAD", cwd=worktree)
    assert any(line.startswith("$ git push --no-verify") for line in lines)


@pytest.mark.parametrize(
    ("checked_out", "branch", "match"),
    [
        ("main", "main", "default branch"),
        (BRANCH, "--force", "invalid branch"),
        ("release/1.2", BRANCH, "not the run's branch"),
    ],
)
async def test_push_refuses(  # noqa: PLR0913, PLR0917
    runner: RecordingRunner, worktree: Path, remote: Path, checked_out: str, branch: str, match: str
) -> None:
    _git("checkout", "-B", checked_out, cwd=worktree)

    with pytest.raises(PushRefusedError, match=match):
        await push_branch(
            _clone(runner, worktree), branch, url=remote.as_uri(), default_branch="main", token=None, log=print
        )
    assert _git("for-each-ref", cwd=remote) == ""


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


@pytest.mark.skipif(not _has_lfs(), reason="needs git-lfs")
async def test_lfs_objects_are_pushed(runner: RecordingRunner, worktree: Path, remote: Path) -> None:
    _git("lfs", "install", "--local", cwd=worktree)  # also installs git-lfs's own pre-push hook, which must not run
    _git("lfs", "track", "*.bin", cwd=worktree)
    (worktree / "model.bin").write_bytes(b"\x00weights\x01" * 64)
    _git("add", ".gitattributes", "model.bin", cwd=worktree)
    _git("commit", "-m", "add a model", cwd=worktree)
    oid = _git("lfs", "ls-files", "--long", cwd=worktree).split()[0]

    await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print
    )

    assert (remote / "lfs" / "objects" / oid[:2] / oid[2:4] / oid).is_file()
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == _git("rev-parse", "HEAD", cwd=worktree)


async def test_the_token_is_only_in_the_push_commands_env(
    runner: RecordingRunner, worktree: Path, remote: Path
) -> None:
    lines: list[str] = []

    await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=TOKEN, log=lines.append
    )

    start = len(runner.fact_git.argv([]))  # the subcommand follows git's path and fact's `-c` settings
    with_token = [
        argv[start : start + 2] for argv, env in runner.calls if any(s in v for s in SECRETS for v in env.values())
    ]
    expected = [["push", "--no-verify"]]
    if _has_lfs():
        expected.insert(0, ["lfs", "push"])
    assert with_token == expected
    assert not any(s in arg for s in SECRETS for argv, _ in runner.calls for arg in argv)
    assert not any(s in line for s in SECRETS for line in lines)
    for path in [worktree / ".git" / "config", remote / "config"]:
        assert not any(s in path.read_text(encoding="utf-8") for s in SECRETS)


async def test_failed_push_raises(runner: RecordingRunner, worktree: Path, remote: Path) -> None:
    shutil.rmtree(remote)

    with pytest.raises(PushError, match="failed"):
        await push_branch(
            _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print
        )


async def test_a_push_that_is_not_a_fast_forward_names_the_remote_head(
    runner: RecordingRunner, worktree: Path, remote: Path, tmp_path: Path
) -> None:
    await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print
    )
    other = tmp_path / "other"
    _git("clone", "-b", BRANCH, remote.as_uri(), str(other), cwd=tmp_path)
    (other / "b.txt").write_text("b\n", encoding="utf-8")
    _git("add", ".", cwd=other)
    _git("-c", "user.name=o", "-c", "user.email=o@example.com", "commit", "-m", "theirs", cwd=other)
    _git("push", "origin", BRANCH, cwd=other)
    theirs = _git("rev-parse", "HEAD", cwd=other)
    (worktree / "c.txt").write_text("c\n", encoding="utf-8")
    _git("add", ".", cwd=worktree)
    _git("commit", "-m", "ours", cwd=worktree)

    with pytest.raises(PushRejectedError) as rejected:
        await push_branch(
            _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print
        )

    assert rejected.value.remote_head == theirs
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == theirs


def test_redactor_hides_token_and_header() -> None:
    redact = redactor(TOKEN)
    header = auth_header(TOKEN)
    assert TOKEN not in redact(f"remote: token {TOKEN}")
    assert header.rpartition(" ")[2] not in redact(header)
    assert redactor(None)("plain") == "plain"


def test_push_config_without_token_has_no_header() -> None:
    env = push_config("https://github.com/a/b.git", None)
    pairs = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(int(env["GIT_CONFIG_COUNT"]))}
    assert not any("extraHeader" in key for key in pairs)
    assert pairs["credential.helper"] == pairs["core.askPass"] == ""
    assert (env["GIT_TERMINAL_PROMPT"], env["GIT_ASKPASS"]) == ("0", "")  # a rejected token fails, never prompts
