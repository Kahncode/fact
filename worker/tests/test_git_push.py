"""
`push_branch` through a real `LocalRunner` to a local bare remote: LFS first, no pre-push hook, the token in env only.

LFS hands git-lfs only the objects the pushed commits add, and runs it not at all when they add none.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from git_push_env by name
import shutil
from pathlib import Path

import pytest
from fact.worker.git_push import push_branch
from fact.worker.push_errors import PushError, PushRefusedError, PushRejectedError
from git_push_env import (
    BRANCH,
    RecordingRunner,
    _clone,
    _commit_lfs,
    _git,
    _has_lfs,
    _lfs_pushes,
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
async def test_the_lfs_objects_of_every_unpushed_commit_are_pushed(
    runner: RecordingRunner, worktree: Path, remote: Path
) -> None:
    first = _commit_lfs(worktree, "model.bin", b"\x00weights\x01" * 64)
    second = _commit_lfs(worktree, "model.bin", b"\x00weights\x02" * 64)  # the same file, changed
    (worktree / "notes.txt").write_text("notes\n", encoding="utf-8")
    _git("add", "notes.txt", cwd=worktree)
    _git("commit", "-m", "notes", cwd=worktree)

    await push_branch(
        _clone(runner, worktree), BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print
    )

    for oid in (first, second):
        assert (remote / "lfs" / "objects" / oid[:2] / oid[2:4] / oid).is_file()
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remote) == _git("rev-parse", "HEAD", cwd=worktree)


@pytest.mark.skipif(not _has_lfs(), reason="needs git-lfs")
async def test_git_lfs_gets_only_the_objects_the_pushed_commits_add(
    runner: RecordingRunner, worktree: Path, remote: Path
) -> None:
    clone = _clone(runner, worktree)
    pushed = _commit_lfs(worktree, "model.bin", b"\x00weights\x01" * 64)
    await push_branch(clone, BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print)
    (worktree / "notes.txt").write_text("notes\n", encoding="utf-8")
    _git("add", "notes.txt", cwd=worktree)
    _git("commit", "-m", "notes", cwd=worktree)
    runner.calls.clear()

    await push_branch(clone, BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print)
    no_object = _lfs_pushes(runner)
    added = _commit_lfs(worktree, "other.bin", b"\x00other\x01" * 64)
    await push_branch(clone, BRANCH, url=remote.as_uri(), default_branch="main", token=None, log=print)

    assert no_object == []  # a push adding no LFS object runs no `git lfs push`
    assert _lfs_pushes(runner) == [[added]]  # never the object pushed before
    assert pushed != added
    assert (remote / "lfs" / "objects" / added[:2] / added[2:4] / added).is_file()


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
