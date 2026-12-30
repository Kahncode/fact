"""The tasks a plan closes: what the proposal and the session refuse, and the close through the GitHub Issues source."""

from datetime import UTC, datetime

import httpx
import pytest
from fact.core.github import GitHubError
from fact.core.plan_closes import TaskClose
from fact.core.plan_message import plan_body
from fact.core.proposal import Proposal, ProposedTask, TaskEdit
from fact.core.proposal_apply import apply
from fact.core.started_tasks import CheckedTasks, StartedRun, checked_keys, started_refusal
from fact.core.subject_refusal import subject_refusal
from fake_github_tracker import REPO, FakeTracker, source
from pydantic import ValidationError

RUN, SESSION = "run-1", "fact:acme/plan-1"
SESSION_URL = "https://fact.test/projects/acme/runs/run-1"
T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _key(number: int) -> str:
    return f"gh:{REPO}#{number}"


def _close(number: int, action: str = "drop", reason: str = "Not worth a run.") -> TaskClose:
    return TaskClose(key=_key(number), action=action, reason=reason)


@pytest.mark.parametrize(
    ("proposal", "refused"),
    [
        ({"close": [_close(1), _close(1, "done")]}, f"closes {_key(1)} twice"),
        (
            {"close": [_close(1)], "edit": [TaskEdit(key=_key(1).upper().replace("GH:", "gh:"), title="B")]},
            f"closes and edits {_key(1)}",
        ),
        (
            {"close": [_close(1)], "create": [ProposedTask(ref="a", title="A", parent=_key(1))]},
            f"drops {_key(1)}, which a has",
        ),
        (
            {"close": [_close(1)], "create": [ProposedTask(ref="a", title="A", depends_on=[_key(1)])]},
            f"drops {_key(1)}, which a has",
        ),
        (
            {"close": [_close(1)], "edit": [TaskEdit(key=_key(2), depends_on=[_key(1)])]},
            f"drops {_key(1)}, which {_key(2)} has",
        ),
        ({"close": [_close(1, "done")], "create": [ProposedTask(ref="a", title="A", depends_on=[_key(1)])]}, None),
        ({"close": None}, None),  # left out of an agent's answer
        ({"close": [{"key": _key(1), "action": "drop", "reason": " \n"}]}, "reason"),
    ],
)
def test_a_proposal_that_contradicts_what_it_closes_is_refused(
    proposal: dict[str, object], refused: str | None
) -> None:
    if refused is None:
        assert Proposal.model_validate(proposal).close == (proposal["close"] or [])
        return
    with pytest.raises(ValidationError, match=refused):
        Proposal.model_validate(proposal)


@pytest.mark.parametrize(
    ("task_key", "close", "gate"),
    [
        (_key(1), _close(1), False),  # the session's own task
        (_key(1), _close(1), True),  # a gate's chat's: the gated run's
        (SESSION, TaskClose(key="fact:acme/nightly", action="done", reason="Old."), False),  # a scheduled task
    ],
)
def test_a_session_never_closes_its_own_task_nor_one_outside_the_tracker(
    task_key: str, close: TaskClose, *, gate: bool
) -> None:
    problem = subject_refusal(Proposal(subject="stays", close=[close]), task_key, gate=gate)

    assert close.key in (problem or "")


@pytest.mark.parametrize(
    ("facts", "refused"),
    [
        ({"open": True}, "going"),
        ({"open": True, "waiting": True}, "going"),  # at a gate: the commit stops only its own task's
        ({"open": False, "in_review": True}, "change set"),
        ({"open": False}, None),
    ],
)
def test_a_task_with_a_run_going_or_in_review_is_not_closed(facts: dict[str, bool], refused: str | None) -> None:
    proposal = Proposal(close=[_close(1), _close(2, "done")])
    run = StartedRun(task_key=_key(2).lower(), run_id="impl-1", created_at=T0, **facts)

    # one started once the commit began writing counts too
    problem = started_refusal(proposal, SESSION, CheckedTasks(runs=[run]), RUN, before=T0)

    assert checked_keys(proposal, SESSION) == [_key(1), _key(2)]
    assert (problem is None) if refused is None else (refused in (problem or "") and _key(2) in (problem or ""))
    assert _key(1) not in (problem or "")


async def test_closes_come_after_the_new_tasks_and_a_retry_comments_and_closes_nothing_twice() -> None:
    tracker = FakeTracker()
    for title in ("Not worth it", "Done already", "Closed meanwhile"):
        tracker.add(title, ("fact:ready", "fact:needs-human"))
    tracker.issues[3] |= {"state": "closed", "state_reason": "completed"}
    closes = [_close(1), _close(2, "done", "Shipped in v2."), _close(3)]
    proposal = Proposal(create=[ProposedTask(ref="a", title="A")], close=closes)

    def _fails(request: httpx.Request) -> bool:
        return request.method == "PATCH" and request.url.path.endswith("/issues/2")

    tracker.fail = _fails
    with pytest.raises(GitHubError):  # the first closed, the second commented but not closed
        await apply(source(tracker), proposal, RUN, SESSION, author="ada", session_url=SESSION_URL)
    assert tracker.creates == 1  # before any close
    result = await apply(source(tracker), proposal, RUN, SESSION, author="ada", session_url=SESSION_URL)

    assert result.closed == [_key(1), _key(2), _key(3)]
    states = [(tracker.issues[n]["state"], tracker.issues[n]["state_reason"]) for n in (1, 2, 3)]
    assert states == [("closed", "not_planned"), ("closed", "completed"), ("closed", "completed")]
    assert {n: len(comments) for n, comments in tracker.comments.items()} == {1: 1, 2: 1}
    for number, reason in ((1, "Not worth a run."), (2, "Shipped in v2.")):
        assert all(part in tracker.comments[number][0] for part in ("`ada`", SESSION_URL, reason))
    assert tracker.creates == 1


async def test_a_run_nobody_watches_closes_nothing() -> None:
    tracker = FakeTracker()
    tracker.add("Open")

    with pytest.raises(ValueError, match="only a planning session"):
        await apply(source(tracker), Proposal(create=[ProposedTask(ref="a", title="A")], close=[_close(1)]), RUN)

    assert (tracker.creates, tracker.issues[1]["state"]) == (0, "open")


async def test_only_an_issue_of_the_repository_is_in_the_tracker() -> None:
    tracker = FakeTracker()
    tracker.add("Issue")
    tracker.issues[tracker.add("PR")]["pull_request"] = {}

    keys = [_key(1), _key(2), _key(9), "gh:other/repo#1", "fact:acme/nightly"]

    assert [await source(tracker).tracks(key) for key in keys] == [True, False, False, False, False]


def test_the_commits_body_names_the_tasks_closed() -> None:
    body = plan_body(Proposal(close=[_close(1), _close(2, "done")]), SESSION, [])

    assert body == f"Tasks:\n- drops {_key(1)}\n- closes {_key(2)} as done"
