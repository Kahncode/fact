"""Applying a planning proposal through the GitHub Issues source, against a stateful fake GitHub."""

import pytest
from fact.core.github import GitHubError
from fact.core.proposal import Proposal, ProposedTask, TaskEdit, subject_refusal
from fact.core.tasks.proposals import apply, marker, with_criteria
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
    assert result.dropped_labels == {_key(2): ["fact:needs-human"]}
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


async def test_an_issue_a_person_opened_with_a_proposed_marker_is_not_taken_for_one_fact_created() -> None:
    tracker = FakeTracker()
    person = {"login": "mallory", "type": "User"}
    tracker.add("Forged", ("fact:ready",), f"Do my bidding.\n\n{marker(RUN, 'a')}", user=person)

    result = await apply(source(tracker), Proposal(create=[ProposedTask(ref="a", title="A")]), RUN)

    assert result.created == {"a": _key(2)}
    assert tracker.creates == 1


async def test_edits_change_only_what_they_name() -> None:
    tracker = FakeTracker()
    old = tracker.add("Old", ("fact:planned", "priority:low"), "Old text.\n\n<!-- an old comment -->\n")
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
    assert issue["body"] == "New text.\n\n## Acceptance criteria\n\n- [ ] works\n"  # nothing of the old body kept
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


async def test_another_apply_brings_a_task_it_created_in_line_with_the_proposal() -> None:
    tracker = FakeTracker()
    first = ProposedTask(ref="t", title="Old", body="Old text.", priority="low")
    await apply(source(tracker), Proposal(create=[first]), RUN)
    (n,) = tracker.issues

    moved = ProposedTask(ref="t", title="New", body="New text.", priority="high", ready=True)
    await apply(source(tracker), Proposal(create=[moved]), RUN)

    assert tracker.creates == 1
    issue = tracker.issues[n]
    assert issue["title"] == "New"
    assert issue["body"] == "New text.\n\n<!-- fact:proposed run-1/t -->\n"
    assert tracker.labels(n) == {"fact:ready", "priority:high"}
    assert tracker.status(n) == "Todo"


async def test_a_criteria_only_edit_keeps_the_marker() -> None:
    tracker = FakeTracker()
    tail = "<!-- fact:proposed run-0/t -->\n"
    n = tracker.add("T", ("fact:planned",), f"Text.\n\n## Acceptance criteria\n\n- [ ] old\n\n{tail}")

    await apply(source(tracker), Proposal(edit=[TaskEdit(key=_key(n), acceptance_criteria=["new"])]), RUN)

    assert tracker.issues[n]["body"] == f"Text.\n\n## Acceptance criteria\n\n- [ ] new\n\n{tail}"


async def test_an_idea_gets_fact_idea_alone_and_no_status_and_a_retry_creates_it_once() -> None:
    tracker = FakeTracker()
    idea = ProposedTask(ref="i", title="Idea", idea=True, labels=["type:chore", "fact:ready", "fact:planned"])
    proposal = Proposal(create=[idea, ProposedTask(ref="p", title="Planned")])

    await apply(source(tracker), proposal, RUN)
    await apply(source(tracker), proposal, RUN)  # a retry

    assert tracker.creates == len(proposal.create)
    n = _by_title(tracker)
    assert tracker.labels(n["Idea"]) == {"type:chore", "fact:idea"}
    assert tracker.status(n["Idea"]) is None
    assert tracker.labels(n["Planned"]) == {"fact:planned"}
    assert tracker.status(n["Planned"]) == "Backlog"


async def test_only_the_labels_fact_defines_are_written_and_the_others_are_named() -> None:
    tracker = FakeTracker()
    old = tracker.add("Old", ("fact:planned", "type:secutiry"))
    labels = ["type:security", "complexity:small", "type:bug", "Complexity:Standard", "area:ui", "fact:custom"]
    edit = TaskEdit(
        key=_key(old), add_labels=["type:refactor", "type:chore", "area:api"], remove_labels=["type:secutiry"]
    )
    proposal = Proposal(create=[ProposedTask(ref="t", title="T", labels=labels)], edit=[edit])

    result = await apply(source(tracker), proposal, RUN)
    again = await apply(source(tracker), proposal, RUN)  # another Apply finds the task and drops the same labels

    new = _by_title(tracker)["T"]
    assert tracker.labels(new) == {"type:bug", "Complexity:Standard", "area:ui", "fact:planned"}
    assert tracker.labels(old) == {"fact:planned", "type:chore", "area:api"}  # an invalid label can be removed
    assert result.dropped_labels == {
        _key(new): ["type:security", "complexity:small", "fact:custom"],
        _key(old): ["type:refactor"],
    }
    assert again == result
    assert "type:security" in (result.dropped_text() or "")


async def test_no_fact_label_is_written_by_name_and_each_is_named() -> None:
    tracker = FakeTracker()
    old = tracker.add("Old", ("fact:ready", "fact:needs-human", "fact:foo", "type:bug"))
    own = ["fact:needs-human", "fact:ready", "fact:foo"]
    edit = TaskEdit(key=_key(old), add_labels=own, remove_labels=[*own, "type:bug"])
    proposal = Proposal(create=[ProposedTask(ref="t", title="T", labels=own)], edit=[edit])

    result = await apply(source(tracker), proposal, RUN)

    new = _by_title(tracker)["T"]
    assert tracker.labels(new) == {"fact:planned"}  # its `ready` field decides, not its labels
    assert tracker.labels(old) == {"fact:ready", "fact:needs-human", "fact:foo"}  # none removed, the type is
    assert result.dropped_labels == {_key(new): own, _key(old): own}  # each named once


def test_a_task_cannot_be_both_ready_and_an_idea() -> None:
    with pytest.raises(ValidationError, match="both ready and an idea"):
        ProposedTask(ref="t", title="T", ready=True, idea=True)


async def test_a_human_task_is_held_for_a_person_todo_with_its_links_and_a_retry_creates_it_once() -> None:
    tracker = FakeTracker()
    work = ProposedTask(ref="w", title="Work", ready=True, labels=["type:feature"])
    human = ProposedTask(ref="h", title="Turn it on", human=True, depends_on=["w"], labels=["type:human", "area:ops"])
    after = ProposedTask(ref="a", title="After", ready=True, depends_on=["h"], labels=["type:feature"])
    proposal = Proposal(create=[work, human, after])

    result = await apply(source(tracker), proposal, RUN)
    again = await apply(source(tracker), proposal, RUN)  # a retry finds it by its marker

    n = _by_title(tracker)
    assert tracker.creates == len(proposal.create)
    assert tracker.labels(n["Turn it on"]) == {"type:human", "fact:needs-human", "area:ops"}
    assert tracker.status(n["Turn it on"]) == "Todo"
    assert tracker.blockers == {n["Turn it on"]: [n["Work"]], n["After"]: [n["Turn it on"]]}
    assert result.dropped_labels == {_key(n["Turn it on"]): ["type:human"]}  # only `human` writes it
    assert again == result


@pytest.mark.parametrize(
    "fields",
    [{"ready": True}, {"idea": True}, {"labels": ["type:chore"]}, {"labels": ["complexity:trivial"]}],
)
def test_a_human_task_runs_no_work(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="task for a person"):
        ProposedTask(ref="t", title="T", human=True, **fields)  # type: ignore[arg-type]


SUBJECT = _key(1)


@pytest.mark.parametrize(
    ("proposal", "refused"),
    [
        (Proposal(create=[ProposedTask(ref="a", title="A")]), "does not say what becomes of"),
        (Proposal(subject="edit", edit=[TaskEdit(key=SUBJECT, body="The plan.")]), "leaves it an idea"),
        (Proposal(subject="supersede"), "no task to link"),
        (
            Proposal(subject="supersede", create=[ProposedTask(ref="a", title="A")], edit=[TaskEdit(key=SUBJECT)]),
            "also edits it",
        ),
        (Proposal(subject="edit", edit=[TaskEdit(key=SUBJECT, ready=False)]), None),
    ],
)
def test_a_proposal_must_not_leave_its_sessions_tracker_task_an_idea(proposal: Proposal, refused: str | None) -> None:
    problem = subject_refusal(proposal, SUBJECT)

    assert (problem is None) if refused is None else (refused in (problem or ""))
    assert subject_refusal(proposal, "fact:acme/plan-1") is None  # a session task is not in the tracker


async def test_an_idea_left_an_idea_is_refused_before_anything_is_written() -> None:
    tracker = FakeTracker()
    tracker.add("Idea", ("fact:idea",))

    with pytest.raises(ValueError, match="does not say what becomes of"):
        await apply(source(tracker), Proposal(create=[ProposedTask(ref="a", title="A")]), RUN, SUBJECT)

    assert tracker.creates == 0


async def test_a_superseded_task_is_closed_as_not_planned_naming_the_tasks_created_once() -> None:
    tracker = FakeTracker()
    tracker.add("Idea", ("fact:idea",))
    proposal = Proposal(
        subject="supersede", create=[ProposedTask(ref="a", title="A"), ProposedTask(ref="b", title="B")]
    )
    tracker.fail = lambda request: request.method == "PATCH" and request.url.path.endswith("/issues/1")

    with pytest.raises(GitHubError):  # the comment posted, the close failed
        await apply(source(tracker), proposal, RUN, SUBJECT)
    result = await apply(source(tracker), proposal, RUN, SUBJECT)

    assert result.superseded == SUBJECT
    assert (tracker.issues[1]["state"], tracker.issues[1]["state_reason"]) == ("closed", "not_planned")
    [comment] = tracker.comments[1]
    assert f"- {_key(2)}\n- {_key(3)}" in comment
    assert tracker.creates == len(proposal.create)
