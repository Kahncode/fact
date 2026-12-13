"""
`checkpoint` with `allowed_paths` (`Agent(paths=...)`) or `read_only` (`converse`), on `LocalRunner` and bare remotes.

A step that touched only allowed paths is pushed as usual; one that touched any other path, committed or not, is
restored to its start and nothing is pushed: only its own changes, as the step before it committed what it left. A
read-only step may touch none, and gets back the files another step left uncommitted before it.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from test_checkpoint by name

from pathlib import Path

import httpx
from fact.core.git_inputs import BranchHeadsInput, CheckpointInput, CheckpointResult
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


type Start = tuple[dict[str, str], dict[str, str]]  # a read-only step's start: each clone's head, its files' tree


async def _start(push: PushActivities, handle: WorkspaceHandle) -> Start:
    trees = await ActivityEnvironment().run(push.worktree_states, BranchHeadsInput(handle=handle))
    return await _since(push, handle), trees


async def _read_only(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], start: Start
) -> CheckpointResult:
    since, trees = start
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, read_only=True, since=since, since_trees=trees
    )
    return await ActivityEnvironment().run(push.checkpoint, spec)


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


async def test_a_refused_step_keeps_what_a_passed_step_before_it_left_uncommitted(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    one = Path(handle.repos[REPOS[0]])
    (one / "src").mkdir()
    (one / "src" / "widget.py").write_text("x = 1\n", encoding="utf-8")  # `implement` passed without committing it
    wip = "wip: implement #1 passed with uncommitted work"
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, wip=wip)
    implemented = await ActivityEnvironment().run(push.checkpoint, spec)
    since = await _since(push, handle)  # `learn` starts
    (one / "build.py").write_text("y = 2\n", encoding="utf-8")  # outside its paths

    result = await _limited(push, handle, repos, since, tuple(implemented.pushed.values()))

    assert (implemented.committed, result.outside) == ([REPOS[0]], {REPOS[0]: ["build.py"]})
    head = _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remotes[REPOS[0]])
    assert _git("log", "-1", "--format=%s", head, cwd=one) == wip
    assert (one / "src" / "widget.py").read_text(encoding="utf-8") == "x = 1\n"  # in the earlier step's commit
    assert not (one / "build.py").exists()


async def test_a_failed_limited_step_commits_no_wip_even_within_its_paths(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout]
) -> None:
    push = PushActivities(runner, None, reporter)
    since = await _since(push, handle)
    one = Path(handle.repos[REPOS[0]])
    (one / "README.md").write_text("edited\n", encoding="utf-8")  # allowed, left uncommitted
    spec = CheckpointInput(
        run_id=handle.run_id,
        handle=handle,
        repos=repos,
        allowed_paths=ALLOWED,
        since=since,
        wip="wip: learn #1 ended failed_error, uncommitted work",
    )

    result = await ActivityEnvironment().run(push.checkpoint, spec)

    assert result == CheckpointResult(dirty=[REPOS[0]])  # as without `wip`: nothing committed, nothing pushed
    assert _git("rev-parse", "HEAD", cwd=one) == since[REPOS[0]]


async def test_a_read_only_step_that_committed_is_undone_and_nothing_pushed(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    start = await _start(push, handle)
    one = Path(handle.repos[REPOS[0]])
    _commit(one, "NOTES.md")  # any path, docs included

    result = await _read_only(push, handle, repos, start)

    assert (result.outside, result.pushed) == ({REPOS[0]: ["NOTES.md"]}, {})
    assert {name: _git("rev-parse", "HEAD", cwd=Path(handle.repos[name])) for name in REPOS} == start[0]
    assert _git("ls-remote", "--heads", str(remotes[REPOS[0]]), BRANCH, cwd=one) == ""
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "failed_error"


async def test_a_read_only_step_s_uncommitted_and_untracked_files_are_removed(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout]
) -> None:
    push = PushActivities(runner, None, reporter)
    start = await _start(push, handle)
    one, two = (Path(handle.repos[name]) for name in REPOS)
    (one / "README.md").write_text("edited\n", encoding="utf-8")
    (two / "scratch.txt").write_text("x\n", encoding="utf-8")

    result = await _read_only(push, handle, repos, start)

    assert result.outside == {REPOS[0]: ["README.md"], REPOS[1]: ["scratch.txt"]}
    assert (one / "README.md").read_text(encoding="utf-8") == "README.md\n"
    assert not (two / "scratch.txt").exists()
    assert all(_git("status", "--porcelain", cwd=Path(handle.repos[name])) == "" for name in REPOS)


async def test_a_read_only_step_that_changed_nothing_records_and_pushes_nothing(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    start = await _start(push, handle)

    result = await _read_only(push, handle, repos, start)

    assert (result.outside, result.pushed, result.recorded) == ({}, {}, False)
    assert await _checkpoint_steps(client, handle.run_id) == []
    one = Path(handle.repos[REPOS[0]])
    assert _git("ls-remote", "--heads", str(remotes[REPOS[0]]), BRANCH, cwd=one) == ""


async def test_a_read_only_step_keeps_what_another_step_left_uncommitted(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout]
) -> None:
    push = PushActivities(runner, None, reporter)
    one = Path(handle.repos[REPOS[0]])
    (one / "README.md").write_text("implement's edit\n", encoding="utf-8")  # a session that asked before committing
    (one / "draft.py").write_text("x = 1\n", encoding="utf-8")
    start = await _start(push, handle)

    untouched = await _read_only(push, handle, repos, start)  # the answer changed nothing: nothing counts
    (one / "draft.py").write_text("x = 2\n", encoding="utf-8")  # the next one edits a file it found
    (one / "answer.txt").write_text("mine\n", encoding="utf-8")
    refused = await _read_only(push, handle, repos, start)

    assert (untouched.outside, untouched.recorded) == ({}, False)
    assert refused.outside == {REPOS[0]: ["answer.txt", "draft.py"]}
    assert (one / "README.md").read_text(encoding="utf-8") == "implement's edit\n"
    assert (one / "draft.py").read_text(encoding="utf-8") == "x = 1\n"
    assert not (one / "answer.txt").exists()
    assert _git("diff", "--name-only", cwd=one) == "README.md"  # as it was: unstaged
    assert _git("ls-files", "--others", "--exclude-standard", cwd=one) == "draft.py"
