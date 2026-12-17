"""
`checkpoint` before a long wait (`before_wait`), on `LocalRunner` and bare remotes: nothing is left in the clones.

A step limited to paths gets back only what it changed outside them, committed or not; the rest is committed as a
`wip:` commit and pushed. A read-only step gets back everything it changed, and another step's uncommitted work is
pushed.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from test_checkpoint by name

from pathlib import Path

from fact.core.git_inputs import BranchHeadsInput, CheckpointInput
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from temporalio.testing import ActivityEnvironment
from test_checkpoint import (  # noqa: F401 - the fixtures
    BRANCH,
    REPOS,
    _commit,
    _git,
    handle,
    remotes,
    reporter,
    repos,
    runner,
)

WIP = "wip: implement #1 before a wait, uncommitted work"


def _remote_files(remote: Path) -> set[str]:
    return set(_git("ls-tree", "-r", "--name-only", BRANCH, cwd=remote).splitlines())


async def _wait_checkpoint(push: PushActivities, spec: CheckpointInput) -> tuple[set[str], str]:
    result = await ActivityEnvironment().run(push.checkpoint, spec)
    assert (result.refused, result.dirty) == (None, [])
    return set(result.pushed), str(result.outside)


async def test_a_limited_step_before_a_wait_loses_only_its_changes_outside_its_paths(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    since = await ActivityEnvironment().run(push.branch_heads, BranchHeadsInput(handle=handle))
    one = Path(handle.repos[REPOS[0]])
    _commit(one, "guide.md")  # allowed, committed
    _commit(one, "widget[1].py")  # outside, committed: its commit is undone, `guide.md` kept
    (one / "notes [draft].md").write_text("draft\n", encoding="utf-8")  # allowed, untracked
    (one / "README.md").write_text("edited\n", encoding="utf-8")  # allowed, uncommitted
    (one / "widget1.py").write_text("x\n", encoding="utf-8")  # outside, untracked: a glob would take `widget[1].py`
    spec = CheckpointInput(
        run_id=handle.run_id,
        handle=handle,
        repos=repos,
        allowed_paths=["**/*.md"],
        since=since,
        wip=WIP,
        before_wait=True,
    )

    pushed, outside = await _wait_checkpoint(push, spec)

    assert pushed == {REPOS[0]}
    assert "widget[1].py" in outside
    assert "widget1.py" in outside
    remote = remotes[REPOS[0]]
    assert _remote_files(remote) == {"README.md", "guide.md", "notes [draft].md"}
    assert _git("show", f"{BRANCH}:README.md", cwd=remote) == "edited"
    assert _git("log", "-1", "--format=%s", BRANCH, cwd=remote) == WIP
    assert _git("status", "--porcelain", cwd=one) == ""  # the workspace holds nothing a teardown would lose


async def test_a_read_only_step_before_a_wait_loses_its_changes_and_pushes_work_left_before_it(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    one = Path(handle.repos[REPOS[0]])
    (one / "draft.py").write_text("another step's\n", encoding="utf-8")  # left uncommitted before the step
    states = BranchHeadsInput(handle=handle)
    since = await ActivityEnvironment().run(push.branch_heads, states)
    trees = await ActivityEnvironment().run(push.worktree_states, states)
    (one / "README.md").write_text("answered\n", encoding="utf-8")  # the read-only step's change
    spec = CheckpointInput(
        run_id=handle.run_id,
        handle=handle,
        repos=repos,
        read_only=True,
        since=since,
        since_trees=trees,
        wip=WIP,
        before_wait=True,
    )

    pushed, _ = await _wait_checkpoint(push, spec)

    assert pushed == {REPOS[0]}
    remote = remotes[REPOS[0]]
    assert _remote_files(remote) == {"README.md", "draft.py"}
    assert _git("show", f"{BRANCH}:README.md", cwd=remote) == "README.md"
