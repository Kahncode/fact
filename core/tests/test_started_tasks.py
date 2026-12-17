"""`started_refusal`: a planning commit never edits a started task, nor supersedes one whose run is still open."""

import pytest
from fact.core.proposal import Proposal, ProposedTask, SubjectFate, TaskEdit
from fact.core.started_tasks import StartedRun, StartedTasks, checked_keys, started_refusal

SUBJECT, OTHER = "gh:acme/widget#5", "gh:acme/widget#6"
OWN_RUN = "plan-1"
NEW = ProposedTask(ref="new", title="feat: the follow-up", parent=OTHER, depends_on=[SUBJECT])
EDIT_SUBJECT = Proposal(create=[NEW], edit=[TaskEdit(key=SUBJECT, ready=True)], subject=SubjectFate.EDIT)
EDIT_OTHER = Proposal(create=[NEW], edit=[TaskEdit(key=OTHER, title="changed")], subject=SubjectFate.SUPERSEDE)
SUPERSEDE = Proposal(create=[NEW], subject=SubjectFate.SUPERSEDE)


def _runs(*runs: tuple[str, str, bool]) -> StartedTasks:
    return StartedTasks(runs=[StartedRun(task_key=key, run_id=run_id, open=is_open) for key, run_id, is_open in runs])


@pytest.mark.parametrize(
    ("proposal", "runs", "refused"),
    [
        (EDIT_SUBJECT, _runs(), None),  # no run: edited as today, the session's own task included
        (EDIT_SUBJECT, _runs((SUBJECT, OWN_RUN, True)), None),  # the committing run itself never counts
        (SUPERSEDE, _runs((SUBJECT, "r1", False)), None),  # its run ended: it may be superseded
        (SUPERSEDE, _runs((OTHER, "r1", True)), None),  # a started parent or blocker of a new task: allowed
        (EDIT_OTHER, _runs((OTHER, "r1", False)), [OTHER, "r1", "ended"]),  # ended, whatever its outcome
        (EDIT_OTHER, _runs((OTHER, "r1", False), (OTHER, "r2", True)), [OTHER, "r2", "still open"]),
        (EDIT_SUBJECT, _runs((SUBJECT, "r1", False)), [SUBJECT, "r1", "supersede it rather than edit it"]),
        (SUPERSEDE, _runs((SUBJECT, "r1", True)), [SUBJECT, "r1", "cannot be superseded"]),
    ],
)
def test_it_refuses_an_edit_of_a_started_task_and_the_supersede_of_one_still_open(
    proposal: Proposal, runs: StartedTasks, refused: list[str] | None
) -> None:
    problem = started_refusal(proposal, SUBJECT, runs, OWN_RUN)

    if refused is None:
        assert problem is None
    else:
        assert problem is not None
        assert all(part in problem for part in refused)


def test_it_checks_the_edited_tasks_and_a_superseded_subject_never_a_parent_or_blocker() -> None:
    assert checked_keys(EDIT_OTHER, SUBJECT) == [OTHER, SUBJECT]
    assert checked_keys(SUPERSEDE, "fact:acme/session-1") == []  # a session task is never superseded in the tracker
