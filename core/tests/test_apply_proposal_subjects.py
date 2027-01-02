"""What a planning commit does with its session's own tracker task, through the GitHub Issues source (`subject`)."""

import pytest
from fact.core.gates import ProposedAnswer
from fact.core.github import GitHubError
from fact.core.plan_subjects import AnswerAction, TaskAnswer
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.proposal_apply import apply
from fact.core.subject_refusal import subject_refusal
from fake_github_tracker import REPO, FakeTracker, source

RUN = "run-1"


def _key(number: int) -> str:
    return f"gh:{REPO}#{number}"


SUBJECT = _key(1)


A = ProposedTask(ref="a", title="A")
RESCHEDULE = TaskAnswer(action=AnswerAction.RESCHEDULE, instructions="Use the new API.")


@pytest.mark.parametrize(
    ("proposal", "idea", "refused"),
    [
        (Proposal(create=[A]), False, "does not say what becomes of"),
        (Proposal(subject="stays", create=[A]), False, None),  # a hold stays open
        (Proposal(subject="stays", create=[A]), True, "never stays one"),
        (Proposal(subject="updated", edit=[TaskEdit(key=SUBJECT, body="The plan.")]), True, "leaves it an idea"),
        (Proposal(subject="updated", edit=[TaskEdit(key=SUBJECT, ready=False)]), True, None),
        (Proposal(subject="stays", edit=[TaskEdit(key=SUBJECT, ready=True)]), False, "only updated edits it"),
        (Proposal(subject="replaced"), True, "with no task created"),
        (Proposal(subject="replaced", create=[A]), True, None),
        (Proposal(subject="waits"), False, "with no task created"),
        (Proposal(subject="waits", create=[A], answer=RESCHEDULE), False, None),
        (Proposal(subject="waits", create=[A], answer=TaskAnswer(action="drop")), False, "only be reschedule"),
        (Proposal(subject="goes_on", create=[A]), False, "gives no answer"),
        (Proposal(subject="goes_on", create=[A], answer=RESCHEDULE), False, None),
        (Proposal(subject="stays", create=[A], answer=RESCHEDULE), False, "an answer goes with goes_on"),
    ],
)
def test_a_proposal_says_what_becomes_of_its_sessions_tracker_task(
    proposal: Proposal,
    idea: bool,  # noqa: FBT001
    refused: str | None,
) -> None:
    problem = subject_refusal(proposal, SUBJECT, idea=idea)

    assert (problem is None) if refused is None else (refused in (problem or ""))
    assert subject_refusal(proposal, "fact:acme/plan-1", idea=idea) is None  # a session task is not in the tracker


@pytest.mark.parametrize(
    ("proposal", "refused"),
    [
        (Proposal(create=[A]), None),
        (Proposal(subject="stays", create=[A]), None),
        (Proposal(subject="waits", create=[A]), "stays so"),
        (Proposal(create=[A], edit=[TaskEdit(key=SUBJECT, ready=True)]), "cannot edit it"),
        (Proposal(subject="stays", create=[A], answer=RESCHEDULE), "leave answer out"),
    ],
)
def test_a_plan_made_after_its_task_closed_leaves_it_as_it_is(proposal: Proposal, refused: str | None) -> None:
    problem = subject_refusal(proposal, SUBJECT, idea=True, closed=True)  # an idea closed is no idea to plan

    assert (problem is None) if refused is None else (refused in (problem or ""))


@pytest.mark.parametrize(
    ("subject", "answer", "refused"),
    [
        ("goes_on", TaskAnswer(action="reschedule"), "done or drop"),  # no run would follow
        ("goes_on", TaskAnswer(action="done", instructions="Then retry."), "takes no instructions"),
        ("goes_on", TaskAnswer(action="done"), None),
        ("waits", RESCHEDULE, "takes no instructions"),
        ("waits", None, None),
    ],
)
def test_a_human_task_is_given_no_answer_for_a_next_run(
    subject: str, answer: TaskAnswer | None, refused: str | None
) -> None:
    problem = subject_refusal(Proposal(subject=subject, create=[A], answer=answer), SUBJECT, human=True)

    assert (problem is None) if refused is None else (refused in (problem or ""))


SCHEDULED = "fact:acme/nightly"  # a scheduled task, whose run waits at a gate as any other
APPROVE = ProposedAnswer(decision="approve", instructions="Keep the old names.")


@pytest.mark.parametrize(
    ("key", "proposal", "refused"),
    [
        (SUBJECT, Proposal(gate_answer=APPROVE), "does not say what becomes of"),  # no plan: the person sends it
        (SUBJECT, Proposal(subject="stays", create=[A]), None),
        (SUBJECT, Proposal(subject="goes_on", create=[A]), "gives the gate no answer"),
        (SUBJECT, Proposal(subject="goes_on", create=[A], gate_answer=APPROVE), None),
        (SUBJECT, Proposal(subject="stays", create=[A], gate_answer=APPROVE), "goes with goes_on"),
        (SUBJECT, Proposal(subject="goes_on", gate_answer=APPROVE, answer=RESCHEDULE), "answered with gate_answer"),
        (SUBJECT, Proposal(subject="waits", create=[A], answer=RESCHEDULE), None),
        (SUBJECT, Proposal(subject="replaced"), "with no task created"),
        (SUBJECT, Proposal(subject="replaced", create=[A]), None),
        (SUBJECT, Proposal(subject="updated", edit=[TaskEdit(key=SUBJECT, ready=True)]), "is started"),
        (SCHEDULED, Proposal(subject="goes_on", create=[A], gate_answer=APPROVE), None),
        (SCHEDULED, Proposal(subject="replaced", create=[A]), "not in the tracker"),
    ],
)
def test_a_gates_chats_plan_says_what_becomes_of_the_gated_runs_task(
    key: str, proposal: Proposal, refused: str | None
) -> None:
    problem = subject_refusal(proposal, key, gate=True)

    assert (problem is None) if refused is None else (refused in (problem or ""))


async def test_an_idea_left_an_idea_is_refused_before_anything_is_written() -> None:
    tracker = FakeTracker()
    tracker.add("Idea", ("fact:idea",))

    with pytest.raises(ValueError, match="does not say what becomes of"):
        await apply(source(tracker), Proposal(create=[ProposedTask(ref="a", title="A")]), RUN, SUBJECT)

    assert tracker.creates == 0


async def test_a_replaced_task_is_closed_as_not_planned_naming_the_tasks_created_once() -> None:
    tracker = FakeTracker()
    tracker.add("Idea", ("fact:idea",))
    proposal = Proposal(subject="replaced", create=[ProposedTask(ref="a", title="A"), ProposedTask(ref="b", title="B")])
    tracker.fail = lambda request: request.method == "PATCH" and request.url.path.endswith("/issues/1")

    with pytest.raises(GitHubError):  # the comment posted, the close failed
        await apply(source(tracker), proposal, RUN, SUBJECT)
    result = await apply(source(tracker), proposal, RUN, SUBJECT)

    assert result.replaced == SUBJECT
    assert (tracker.issues[1]["state"], tracker.issues[1]["state_reason"]) == ("closed", "not_planned")
    [comment] = tracker.comments[1]
    assert f"- {_key(2)}\n- {_key(3)}" in comment
    assert tracker.creates == len(proposal.create)


async def test_a_task_that_waits_is_blocked_by_each_task_created_and_stays_open() -> None:
    tracker = FakeTracker()
    tracker.add("Held", ("fact:ready", "fact:needs-human"))
    proposal = Proposal(subject="waits", create=[ProposedTask(ref="a", title="A"), ProposedTask(ref="b", title="B")])

    result = await apply(source(tracker), proposal, RUN, SUBJECT)

    assert tracker.blockers == {1: [2, 3]}
    assert tracker.issues[1]["state"] == "open"
    assert result.replaced is None
