"""`started_refusal`: a planning commit never edits a started task, nor replaces one whose run is working."""

from datetime import UTC, datetime

import pytest
from fact.core.plan_subjects import AnswerAction, SubjectFate, TaskAnswer
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.started_tasks import StartedRun, StartedTasks, checked_keys, started_refusal

SUBJECT, OTHER = "gh:acme/widget#5", "gh:acme/widget#6"
OWN_RUN = "plan-1"
NEW = ProposedTask(ref="new", title="feat: the follow-up", parent=OTHER, depends_on=[SUBJECT])
EDIT_SUBJECT = Proposal(create=[NEW], edit=[TaskEdit(key=SUBJECT, ready=True)], subject=SubjectFate.UPDATED)
EDIT_OTHER = Proposal(create=[NEW], edit=[TaskEdit(key=OTHER, title="changed")], subject=SubjectFate.REPLACED)
REPLACE = Proposal(create=[NEW], subject=SubjectFate.REPLACED)
DROP = Proposal(create=[NEW], subject=SubjectFate.GOES_ON, answer=TaskAnswer(action=AnswerAction.DROP))
WAIT = Proposal(create=[NEW], subject=SubjectFate.WAITS)


T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _runs(
    *runs: tuple[str, str, bool], at: datetime = T0, waiting: bool = False, in_review: bool = False
) -> StartedTasks:
    facts = {"created_at": at, "in_review": in_review}
    started = [StartedRun(task_key=k, run_id=r, open=o, waiting=o and waiting, **facts) for k, r, o in runs]
    return StartedTasks(runs=started)


@pytest.mark.parametrize(
    ("proposal", "runs", "refused"),
    [
        (EDIT_SUBJECT, _runs(), None),  # no run: edited as today, the session's own task included
        (EDIT_SUBJECT, _runs((SUBJECT, OWN_RUN, True)), None),  # the committing run itself never counts
        (REPLACE, _runs((SUBJECT, "r1", False)), None),  # its run ended: it may be replaced
        (REPLACE, _runs((SUBJECT, "r1", True), waiting=True), None),  # its run waits at a gate: the commit stops it
        (WAIT, _runs((SUBJECT, "r1", True), waiting=True), None),
        (REPLACE, _runs((OTHER, "r1", True)), None),  # a started parent or blocker of a new task: allowed
        (EDIT_OTHER, _runs((OTHER, "r1", False)), [OTHER, "r1", "ended"]),  # ended, whatever its outcome
        (EDIT_OTHER, _runs((OTHER, "r1", False), (OTHER, "r2", True)), [OTHER, "r2", "still open"]),
        (EDIT_SUBJECT, _runs((SUBJECT, "r1", False)), [SUBJECT, "r1", "rather than update it"]),
        (REPLACE, _runs((SUBJECT, "r1", True)), [SUBJECT, "r1", "cannot be replaced while", "working"]),
        (WAIT, _runs((SUBJECT, "r1", True)), [SUBJECT, "r1", "cannot be made to wait while"]),
        (DROP, _runs((SUBJECT, "r1", False)), None),
        (DROP, _runs((SUBJECT, "r1", True), waiting=True), [SUBJECT, "r1", "cannot be dropped", "going"]),
        (DROP, _runs((SUBJECT, "r1", False), in_review=True), [SUBJECT, "r1", "cannot be dropped", "change set"]),
    ],
)
def test_it_refuses_an_edit_of_a_started_task_and_ending_one_whose_run_works(
    proposal: Proposal, runs: StartedTasks, refused: list[str] | None
) -> None:
    problem = started_refusal(proposal, SUBJECT, runs, OWN_RUN)

    if refused is None:
        assert problem is None
    else:
        assert problem is not None
        assert all(part in problem for part in refused)


@pytest.mark.parametrize(("created_at", "refused"), [(T0, False), (datetime(2026, 11, 30, tzinfo=UTC), True)])
def test_a_run_created_once_the_commit_began_writing_never_counts(created_at: datetime, refused: bool) -> None:  # noqa: FBT001
    runs = _runs((SUBJECT, "r1", True), at=created_at)  # the session's own task, which its edit marked ready

    problem = started_refusal(EDIT_SUBJECT, SUBJECT, runs, OWN_RUN, before=T0)

    assert (problem is not None) is refused


def test_it_checks_the_edited_tasks_and_a_subject_it_ends_never_a_parent_or_blocker() -> None:
    assert checked_keys(EDIT_OTHER, SUBJECT) == [OTHER, SUBJECT]
    assert checked_keys(WAIT, SUBJECT) == [SUBJECT]
    assert checked_keys(DROP, SUBJECT) == [SUBJECT]
    assert checked_keys(REPLACE, "fact:acme/session-1") == []  # a session task is never replaced in the tracker
