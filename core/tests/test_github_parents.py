"""Parent issues and sub-issues in the GitHub source: the parent's label gates, open sub-issues are dependencies."""

from fact.core.tasks import GitHubIssuesSource
from fake_github_issues import FakeGitHub, closed, issue, source

READY = "fact:ready"
PLANNED = "fact:planned"


async def _check(src: GitHubIssuesSource, n: int) -> tuple[list[str], str | None]:
    """Read what a start reads of issue #n: its dependencies not done, and its ancestor not ready."""
    task = await src.get(f"gh:acme/app#{n}")
    assert task is not None
    missing = [d for d in task.depends_on if not await src.deps_done(task.model_copy(update={"depends_on": [d]}))]
    return missing, await src.not_ready_ancestor(task.key)


async def test_a_sub_issue_waits_for_its_parent_to_be_ready() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(PLANNED,)))
    github.add(issue(2, labels=(READY,)), parent=1)
    assert await _check(source(github), 2) == ([], "gh:acme/app#1")

    github.issues["acme/app", 1]["labels"] = [{"name": READY}]
    # the parent is ready now, but waits on its open sub-issue; the sub-issue runs
    assert await _check(source(github), 2) == ([], None)
    assert await _check(source(github), 1) == (["gh:acme/app#2"], None)


async def test_a_grandchild_waits_on_its_grandparent() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(PLANNED,)))
    github.add(issue(2, labels=(READY,)), parent=1)
    github.add(issue(3, labels=(READY,)), parent=2)
    assert await _check(source(github), 3) == ([], "gh:acme/app#1")

    github.issues["acme/app", 1]["labels"] = [{"name": READY}]
    assert await _check(source(github), 3) == ([], None)


async def test_open_sub_issues_hold_their_parent() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(READY, "type:feature")))
    github.add(issue(2), parent=1)  # open, not even ready: it still holds the parent
    github.add(closed(3, reason="not_planned"), parent=1)
    assert await _check(source(github), 1) == (["gh:acme/app#2"], None)

    github.issues["acme/app", 2].update(state="closed", state_reason="duplicate")  # any close reason will do
    task = await source(github).get("gh:acme/app#1")
    assert task is not None
    assert task.depends_on == []


async def test_a_parent_runs_by_its_work_type_whatever_the_label_order() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(READY, "type:epic", "type:chore")))
    github.add(issue(3, labels=(READY, "type:chore", "type:epic")))
    github.add(issue(5, labels=(READY,)))  # a leaf without a type label runs as a feature
    src = source(github)
    assert [(await src.get(f"gh:acme/app#{n}")).type for n in (1, 3, 5)] == ["chore", "chore", "feature"]  # type: ignore[union-attr]


async def test_one_parent_request_per_issue_per_read() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(READY,), sub_issues_summary={"total": 2, "completed": 0}))
    github.add(issue(2, labels=(READY,), sub_issues_summary={"total": 0, "completed": 0}), parent=1)
    github.add(issue(3, labels=(READY,), sub_issues_summary={"total": 0, "completed": 0}), parent=1)
    src = source(github)
    await src.get("gh:acme/app#1")  # its sub-issues listing gives #2 and #3 their parent
    for key in ("gh:acme/app#1", "gh:acme/app#2", "gh:acme/app#3"):
        assert await src.not_ready_ancestor(key) is None
    assert github.paths("/parent") == ["/repos/acme/app/issues/1/parent"]
    assert github.paths("/sub_issues") == ["/repos/acme/app/issues/1/sub_issues"]


async def test_internal_keys_have_no_ancestor() -> None:
    assert await source(FakeGitHub()).not_ready_ancestor("fact:acme/nightly") is None


async def test_a_blocker_on_the_parent_holds_its_sub_issue() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(READY,)))
    github.add(issue(2, labels=(READY,)), parent=1)
    github.add(issue(9))
    github.blocked_by[1] = [github.issues["acme/app", 9]]
    assert await _check(source(github), 2) == (["gh:acme/app#9"], None)

    github.issues["acme/app", 9].update(state="closed", state_reason="completed")
    assert await _check(source(github), 2) == ([], None)


async def test_a_grandparent_blocker_and_a_parent_depends_on_line_hold_the_grandchild() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(READY,)))
    github.add(issue(2, labels=(READY,), body="Depends on #8\n"), parent=1)
    github.add(issue(3, labels=(READY,)), parent=2)
    github.add(issue(8))
    github.add(issue(9))
    github.blocked_by[1] = [github.issues["acme/app", 9]]
    assert await _check(source(github), 3) == (["gh:acme/app#8", "gh:acme/app#9"], None)

    github.issues["acme/app", 9].update(state="closed", state_reason="completed")
    assert await _check(source(github), 3) == (["gh:acme/app#8"], None)  # #8 still holds it through #2's line
    github.issues["acme/app", 8].update(state="closed", state_reason="completed")
    assert await _check(source(github), 3) == ([], None)


async def test_a_parents_open_sub_issues_do_not_hold_their_siblings() -> None:
    github = FakeGitHub()
    github.add(issue(1, labels=(READY,)))
    github.add(issue(2, labels=(READY,)), parent=1)
    github.add(issue(3), parent=1)  # open, not ready
    task = await source(github).get("gh:acme/app#2")
    assert task is not None
    assert task.depends_on == []
