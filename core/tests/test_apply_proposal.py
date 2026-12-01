"""Applying a planning proposal through the GitHub Issues source, against a stateful fake GitHub."""

import pytest
from fact.core.github import GitHubError
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.tasks.github_writes import CONTEXT_END, CONTEXT_START
from fact.core.tasks.proposals import apply, with_criteria
from fake_github_tracker import REPO, FakeTracker, source
from pydantic import ValidationError

RUN = "run-1"

PLAN = Proposal(
    create=[
        # listed before what they depend on: the order is the proposal's parents and dependencies, not the list's
        ProposedTask(ref="api", title="API", parent="epic", depends_on=["model"], ready=True, labels=["type:feature"]),
        ProposedTask(ref="ui", title="UI", parent="epic", ready=True, labels=["type:feature", "fact:needs-human"]),
        ProposedTask(
            ref="model", title="Model", parent="epic", ready=True, priority="high", acceptance_criteria=["a test"]
        ),
        ProposedTask(ref="epic", title="Epic", body="## Goal\n\nShip it.", labels=["type:epic"]),
    ]
)


def _key(number: int) -> str:
    return f"gh:{REPO}#{number}"


def _by_title(tracker: FakeTracker) -> dict[str, int]:
    return {issue["title"]: n for n, issue in tracker.issues.items()}


async def test_a_parent_with_three_sub_issues_and_a_dependency() -> None:
    tracker = FakeTracker()

    result = await apply(source(tracker), PLAN, RUN)

    n = _by_title(tracker)
    assert list(n) == ["Epic", "UI", "Model", "API"]  # each after its parent and blockers, else in the list's order
    assert result.created == {"epic": _key(1), "ui": _key(2), "model": _key(3), "api": _key(4)}
    assert tracker.labels(n["Epic"]) == {"type:epic", "fact:planned"}
    assert tracker.labels(n["Model"]) == {"fact:ready", "priority:high"}
    assert tracker.labels(n["UI"]) == {"type:feature", "fact:ready"}  # never a label only the factory sets
    assert tracker.parents == {n["Model"]: n["Epic"], n["API"]: n["Epic"], n["UI"]: n["Epic"]}
    assert tracker.blockers == {n["API"]: [n["Model"]]}
    assert {title: tracker.status(i) for title, i in n.items()} == {
        "Epic": "Backlog",
        "Model": "Todo",
        "API": "Todo",
        "UI": "Todo",
    }
    assert "## Acceptance criteria\n\n- [ ] a test\n" in tracker.issues[n["Model"]]["body"]


async def test_a_retry_after_a_partial_failure_creates_nothing_twice() -> None:
    tracker = FakeTracker()
    tracker.fail = lambda request: request.method == "POST" and request.url.path.endswith("/sub_issues")

    with pytest.raises(GitHubError):  # Epic done, UI created but not yet its sub-issue
        await apply(source(tracker), PLAN, RUN)
    assert sorted(_by_title(tracker)) == ["Epic", "UI"]
    result = await apply(source(tracker), PLAN, RUN)
    again = await apply(source(tracker), PLAN, RUN)  # another Apply of the same run

    assert tracker.creates == len(PLAN.create)
    assert result == again
    n = _by_title(tracker)
    assert tracker.blockers == {n["API"]: [n["Model"]]}
    assert tracker.parents == {n["UI"]: n["Epic"], n["Model"]: n["Epic"], n["API"]: n["Epic"]}


async def test_edits_change_only_what_they_name_and_keep_the_context_section() -> None:
    tracker = FakeTracker()
    context = f"{CONTEXT_START}\nfact's\n{CONTEXT_END}\n"
    old = tracker.add("Old", ("fact:planned", "priority:low"), f"Old text.\n\n{context}")
    blocker = tracker.add("Blocker", ("fact:ready",))
    edit = TaskEdit(key=_key(old), body="New text.", acceptance_criteria=["works"], ready=True, priority="high")
    proposal = Proposal(
        create=[ProposedTask(ref="new", title="New", ready=True)],
        edit=[edit, TaskEdit(key=_key(blocker), title="Blocker, renamed", depends_on=["new"])],
    )

    result = await apply(source(tracker), proposal, RUN)

    assert result.edited == [_key(old), _key(blocker)]
    issue = tracker.issues[old]
    assert issue["title"] == "Old"
    assert issue["body"] == f"New text.\n\n## Acceptance criteria\n\n- [ ] works\n\n{context}"
    assert tracker.labels(old) == {"fact:ready", "priority:high"}
    assert tracker.status(old) == "Todo"
    assert tracker.issues[blocker]["title"] == "Blocker, renamed"
    assert tracker.blockers == {blocker: [_by_title(tracker)["New"]]}


@pytest.mark.parametrize(
    "create",
    [
        [ProposedTask(ref="a", title="A"), ProposedTask(ref="a", title="B")],
        [ProposedTask(ref="a", title="A", parent="nowhere")],
        [ProposedTask(ref="a", title="A", depends_on=["b"]), ProposedTask(ref="b", title="B", parent="a")],
    ],
    ids=["repeated ref", "unknown ref", "cycle"],
)
def test_a_proposal_refuses_bad_references(create: list[ProposedTask]) -> None:
    with pytest.raises(ValidationError):
        Proposal(create=create)


def test_with_criteria_replaces_the_section_up_to_the_next_heading() -> None:
    body = "## Goal\n\nG\n\n## Acceptance criteria\n\n- [ ] old\n\n## Notes\n\nN"
    assert with_criteria(body, ["new"]) == "## Goal\n\nG\n\n## Acceptance criteria\n\n- [ ] new\n\n## Notes\n\nN"
