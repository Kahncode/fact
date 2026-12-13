"""
The check before every push, on merge commits.

A held secret written while resolving a conflict, or in a commit before the merge, refuses the push; a clean merge is
not flagged for what its parents brought.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from push_secrets_env by name
import subprocess
from pathlib import Path

from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from push_secrets_env import (
    BRANCH,
    OAUTH_TOKEN,
    REPO,
    _checkpoint,
    _commit,
    _git,
    _remote_head,
    handle,  # noqa: F401 - fixture
    push,  # noqa: F401 - fixture
    remote,  # noqa: F401 - fixture
    reporter,  # noqa: F401 - fixture
    repos,  # noqa: F401 - fixture
    runner,  # noqa: F401 - fixture
)


def _merge(clone: Path, branch: str) -> bool:
    """Merge `branch` into the checked-out one; False when it stopped on a conflict."""
    argv = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "merge", "--no-edit", branch]
    return subprocess.run(argv, cwd=clone, capture_output=True, check=False).returncode == 0  # noqa: S603


async def test_a_held_secret_written_while_resolving_a_merge_conflict_refuses_the_push(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    _git("branch", "side", cwd=clone)
    _commit(clone, {"notes.txt": "one\nours\nthree\n"})
    _git("checkout", "-q", "side", cwd=clone)
    _commit(clone, {"notes.txt": "one\ntheirs\nthree\n"})
    _git("checkout", "-q", BRANCH, cwd=clone)
    assert not _merge(clone, "side")
    merge = _commit(clone, {"notes.txt": f"one\nours\ntheirs\nkey = {OAUTH_TOKEN}\nthree\n"}, message="merge side")

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert f"commit {merge[:12]}, notes.txt, line 4: Claude Code OAuth token" in result.secret
    assert "line 2" not in result.secret  # and not line 3: each parent's own line is not the merge's
    assert _remote_head(remote) == ""


async def test_a_held_secret_in_a_commit_before_a_merge_whose_resolution_drops_lines_refuses_the_push(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    _git("branch", "side", cwd=clone)
    early = _commit(clone, {"key.txt": f"key = {OAUTH_TOKEN}\n"}, message="add key")
    _commit(clone, {"notes.txt": "one\nours\nthree\n"})
    _git("checkout", "-q", "side", cwd=clone)
    _commit(clone, {"notes.txt": "one\ntheirs\nthree\n"})
    _git("checkout", "-q", BRANCH, cwd=clone)
    assert not _merge(clone, "side")
    _commit(clone, {"notes.txt": "one\nmerged\nthree\n"}, message="merge side")  # drops each parent's line

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert f"commit {early[:12]}, key.txt, line 1: Claude Code OAuth token" in result.secret
    assert _remote_head(remote) == ""


async def test_a_clean_merge_is_not_flagged_for_what_its_parents_brought(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path, tmp_path: Path
) -> None:
    seed = tmp_path / "seed"  # the default branch gains a line holding a held value, already on the remote
    _commit(seed, {"README.md": f"hello\n{OAUTH_TOKEN}\n"})
    _git("push", "-q", "origin", "HEAD:main", cwd=seed)
    clone = Path(handle.repos[REPO])
    _git("fetch", "-q", "origin", "main", cwd=clone)
    _commit(clone, {"a.txt": "a\n"})
    assert _merge(clone, "origin/main")
    head = _git("rev-parse", "HEAD", cwd=clone)

    result = await _checkpoint(push, handle, repos)

    assert (result.pushed, result.secret) == ({REPO: head}, None)
    assert _remote_head(remote) == head
