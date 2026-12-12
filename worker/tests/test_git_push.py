"""
`push_branch` through a real `LocalRunner` to a local bare remote: LFS first, no pre-push hook, the token in env only.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from git_push_env by name
import shutil
from pathlib import Path

import pytest
from fact.worker.git_push import (
    PushError,
    PushRefusedError,
    PushRejectedError,
    auth_header,
    push_branch,
    push_config,
    redactor,
)
from git_push_env import (
    BRANCH,
    SECRETS,
    TOKEN,
    RecordingRunner,
    _clone,
    _git,
    _has_lfs,
    remote,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
    worktree,  # noqa: F401 - fixture
)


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
