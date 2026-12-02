"""
`checkpoint` with `allowed_paths` (`Agent(paths=...)`) on `LocalRunner` against local bare remotes.

A step that touched only allowed paths is pushed as usual; one that touched any other path, committed or not, is
restored to its start and nothing is pushed.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from test_checkpoint by name

from pathlib import Path

import httpx
from fact.core.activity_contract import BranchHeadsInput, CheckpointInput, CheckpointResult
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment
from test_checkpoint import (  # noqa: F401 - the fixtures
    BRANCH,
    REPOS,
    _checkpoint_steps,
    _commit,
    _git,
    handle,
    remotes,
    reporter,
    repos,
    runner,
)

ALLOWED = ["docs/**", "**/*.md"]


async def _limited(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], since: dict, pushed: tuple[str, ...] = ()
) -> CheckpointResult:
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, allowed_paths=ALLOWED, since=since, pushed_heads=list(pushed)
    )
    return await ActivityEnvironment().run(push.checkpoint, spec)


async def _since(push: PushActivities, handle: WorkspaceHandle) -> dict[str, str]:
    return await ActivityEnvironment().run(push.branch_heads, BranchHeadsInput(handle=handle))


async def test_a_step_touching_only_allowed_paths_is_pushed(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    since = await _since(push, handle)
    one = Path(handle.repos[REPOS[0]])
    (one / "docs").mkdir()
    head = _commit(one, "docs/guide.txt")

    result = await _limited(push, handle, repos, since)

    assert (result.pushed, result.refused, result.outside) == ({REPOS[0]: head}, None, {})
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remotes[REPOS[0]]) == head


async def test_a_commit_outside_the_allowed_paths_is_undone_and_nothing_pushed(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    since = await _since(push, handle)
    one, two = (Path(handle.repos[name]) for name in REPOS)
    _commit(one, "NOTES.md")  # allowed, but undone with the rest: the step pushes nothing
    _commit(one, "widget.py")
    _commit(two, "CHANGELOG.md")

    result = await _limited(push, handle, repos, since)

    assert result.outside == {REPOS[0]: ["widget.py"]}
    assert (result.pushed, result.recorded) == ({}, True)
    assert result.refused is not None
    assert {name: _git("rev-parse", "HEAD", cwd=Path(handle.repos[name])) for name in REPOS} == since
    for name in REPOS:
        assert _git("ls-remote", "--heads", str(remotes[name]), BRANCH, cwd=one) == ""  # never pushed
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert (step["outcome"], step["outputs"]["refused"]) == ("failed_error", {REPOS[0]: ["widget.py"]})


async def test_a_commit_after_one_a_long_wait_pushed_is_undone_back_to_the_pushed_one(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    since = await _since(push, handle)
    one = Path(handle.repos[REPOS[0]])
    docs = _commit(one, "NOTES.md")
    waited = await _limited(push, handle, repos, since)  # the checkpoint before a question's wait
    _commit(one, "widget.py")  # after the answer

    result = await _limited(push, handle, repos, since, tuple(waited.pushed.values()))

    assert (waited.pushed, result.outside) == ({REPOS[0]: docs}, {REPOS[0]: ["widget.py"]})
    assert _git("rev-parse", "HEAD", cwd=one) == docs
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remotes[REPOS[0]]) == docs


async def test_uncommitted_and_untracked_files_outside_are_refused_and_removed(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout]
) -> None:
    push = PushActivities(runner, None, reporter)
    since = await _since(push, handle)
    one, two = (Path(handle.repos[name]) for name in REPOS)
    (one / "README.md").write_text("edited\n", encoding="utf-8")  # allowed, but restored too
    (two / "src").mkdir()
    (two / "src" / "new.py").write_text("x = 1\n", encoding="utf-8")

    result = await _limited(push, handle, repos, since)

    assert result.outside == {REPOS[1]: ["src/new.py"]}
    assert result.dirty == []
    assert not (two / "src").exists()
    assert (one / "README.md").read_text(encoding="utf-8") == "README.md\n"
