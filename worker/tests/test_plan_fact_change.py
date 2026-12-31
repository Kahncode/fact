"""
A chat's work branch holding a spec change and a `.fact/` change, in real clones (`fact.worker.fact_change`).

Its turns may change those alone; its commit pushes the spec apart, without any `.fact/` file, and keeps the rest.
"""

from pathlib import Path

import pytest
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.plan_inputs import LandPlanInput, LandPlanResult
from fact.core.tasks import spec_branch
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from planning_git import BRANCH, REPO, commit, git, handle, head_of, other, remote, reporter, repos, runner
from temporalio.testing import ActivityEnvironment

SPEC = spec_branch(BRANCH)
__all__ = ["handle", "other", "remote", "reporter", "repos", "runner"]  # fixtures


@pytest.fixture
def push(runner: LocalRunner, reporter: StepReporter) -> PushActivities:
    return PushActivities(runner, None, reporter)


async def _land(push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], n: int) -> LandPlanResult:
    spec = LandPlanInput(run_id=handle.run_id, handle=handle, repos=repos, fact_home=REPO, attempt=n)
    return await ActivityEnvironment().run(push.land_plan, spec)


async def _turn_ends(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], start: str, home: str = REPO
) -> CheckpointResult:
    spec = CheckpointInput(
        run_id=handle.run_id,
        handle=handle,
        repos=repos,
        planning=True,
        allowed_paths=["docs/**"],
        chat_paths=True,
        fact_home=home,
        since={REPO: start},
    )
    return await ActivityEnvironment().run(push.checkpoint, spec)


def _changed(remote: Path, branch: str) -> list[str]:
    """Return the files a PR of `branch` shows: against its merge base with `main`."""
    return git("diff", "--name-only", f"main...{branch}", cwd=remote).splitlines()


async def test_the_spec_lands_without_the_fact_files_which_the_work_branch_then_holds_alone(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path, other: Path
) -> None:
    clone = Path(handle.repos[REPO])
    commit(other, ".fact/project.yaml", "name: acme\n")
    commit(other, ".fact/old.yaml")
    git("push", "origin", "HEAD:main", cwd=other)
    git("pull", "-q", "--no-rebase", "--no-edit", "origin", "main", cwd=clone)
    commit(clone, "docs/spec/plan.md", "first\nthe decision\n")
    git("rm", "-q", ".fact/old.yaml", cwd=clone)
    commit(clone, ".fact/project.yaml", "name: acme\npools: []\n")
    commit(other, "README.md")  # main moved on meanwhile
    git("push", "origin", "HEAD:main", cwd=other)

    first = await _land(push, handle, repos, 1)
    again = await _land(push, handle, repos, 2)  # the PR's checks failed, say: its branch only grows

    assert (first.branches, first.fact_head) == ({REPO: SPEC}, head_of(remote, BRANCH))
    assert _changed(remote, SPEC) == ["docs/spec/plan.md"]
    git("merge-base", "--is-ancestor", first.pushed[REPO], again.pushed[REPO], cwd=remote)

    git("fetch", "-q", "origin", cwd=other)
    git("merge", "--squash", "-q", f"origin/{SPEC}", cwd=other)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "docs(spec): decided", cwd=other)
    git("push", "origin", "HEAD:main", cwd=other)
    landed = await _land(push, handle, repos, 3)

    assert landed.pushed == {}  # nothing of the spec is left, so committing again opens no PR of it
    assert head_of(remote, SPEC) is None
    assert _changed(remote, BRANCH) == [".fact/old.yaml", ".fact/project.yaml"]


async def test_a_turn_may_change_the_planning_paths_and_the_homes_fact_folder(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout]
) -> None:
    clone = Path(handle.repos[REPO])
    start = git("rev-parse", "HEAD", cwd=clone)
    commit(clone, "docs/spec/plan.md", "first\nmore\n")
    commit(clone, ".fact/project.yaml", "name: acme\n")

    result = await _turn_ends(push, handle, repos, start)

    assert result.pushed == {REPO: git("rev-parse", "HEAD", cwd=clone)}
    assert (result.outside, result.work_files) == ({}, 1)  # the spec's files alone need a commit subject
    assert result.fact_tree == git("rev-parse", "HEAD:.fact", cwd=clone)


@pytest.mark.parametrize(("path", "home"), [("src/app.py", REPO), (".fact/project.yaml", "acme/home")])
async def test_a_turn_that_changed_another_path_is_restored_whole_and_pushes_nothing(  # noqa: PLR0913, PLR0917
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path, path: str, home: str
) -> None:
    clone = Path(handle.repos[REPO])
    start = git("rev-parse", "HEAD", cwd=clone)
    commit(clone, "docs/spec/plan.md", "first\nmore\n")
    commit(clone, path)

    result = await _turn_ends(push, handle, repos, start, home)

    assert (result.outside, result.pushed) == ({REPO: [path]}, {})
    assert git("rev-parse", "HEAD", cwd=clone) == start
    assert head_of(remote, BRANCH) is None
