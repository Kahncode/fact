"""
`Standard` asks on the issue: a blocked agent's question is posted there, and maintainers' mentions of the App answer it.

Each `wait_for_answer` that returns new comments starts one `answer` session: `continue` resumes the blocked session,
`ask` posts its reply and waits again, `stop` ends the run; the inbox answers too, and wins.
"""

from datetime import UTC, datetime

from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    COLLECT_COMMENTS,
    POST_REPLIES,
    PREPARE_WORKSPACE,
    RECORD_GATE_ANSWERED,
    RECORD_GATE_OPENED,
    RECORD_RUN_SLOT,
    RECORD_STEP_OUTCOME,
    REPORT_STATUS,
    RESTORE_SESSION,
    SAVE_SESSION,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_ANSWER,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import GateDecision
from fact.core.git_inputs import CheckpointResult
from fact.core.review_inputs import Comment
from fact.core.types import RunResult
from gate_harness import answer as answer_gate
from gate_harness import until_status
from standard_fakes import FakeActivities
from standard_harness import finished, run_standard, started_standard
from standard_inputs import ISSUE, REPO, issue_run_input
from standard_question_fakes import answer, blocked

QUESTION = "Use the v1 or the v2 widget API?"
AT = datetime(2026, 11, 27, 13, tzinfo=UTC)
TWICE = 2


def _mention(comment_id: int, body: str) -> Comment:
    return Comment(id=comment_id, comment_type="comment", author="octo", body=f"@sofact-dev {body}", created_at=AT)


def _sessions(fakes: FakeActivities, prompt: str) -> list:
    return [s for s in fakes.of(AGENT_STEP) if s.prompt_name == prompt]


def _events(fakes: FakeActivities) -> list[str]:
    return [r.event for r in fakes.of(REPORT_STATUS)]


async def test_continue_answers_the_gate_and_resumes_the_session_with_the_thread() -> None:
    thread = [_mention(41, "v2, please")]
    fakes = FakeActivities(
        implement_script=[blocked(QUESTION)],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions="Use the v2 API.")],
        gate_decisions=None,  # the issue answers
    )
    result, _ = await run_standard(fakes, "run-ask-continue", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    opened = next(r for r in fakes.of(REPORT_STATUS) if r.event == "gate_opened")
    assert QUESTION in opened.detail
    assert "@sofact-dev in a comment here, or **Answer** it in fact's inbox (or **Stop** the run)." in opened.detail
    assert "approve" not in opened.detail.lower()
    assert _events(fakes).count("gate_answered") == 1  # removes `fact:needs-human`
    (gate,) = fakes.gates(RECORD_GATE_OPENED)
    assert (gate.details["human_need"], gate.details["question"]) == ("instruction", QUESTION)
    (wait,) = fakes.of(WAIT_FOR_ANSWER)
    assert (wait.repo, wait.number, wait.since, wait.handled) == (REPO, ISSUE, gate.opened_at, [])
    (collect,) = fakes.of(COLLECT_COMMENTS)
    assert (collect.pull_request, collect.mentioning_app, collect.since) == (False, True, gate.opened_at)
    (session,) = _sessions(fakes, "answer")
    assert QUESTION in session.context
    assert "v2, please" in session.context
    (answered,) = fakes.gates(RECORD_GATE_ANSWERED)
    assert (answered.decision, answered.note) == ("approve", "Use the v2 API.")
    _, resumed = _sessions(fakes, "implement")
    assert resumed.resume_session_id == "s-1"
    assert "Use the v2 API." in resumed.context
    assert "v2, please" in resumed.context  # the thread
    assert fakes.of(POST_REPLIES) == []


async def test_a_question_holds_no_workspace_and_the_answer_resumes_the_session_restored_from_the_store() -> None:
    thread = [_mention(41, "v2, please")]
    fakes = FakeActivities(
        implement_script=[blocked(QUESTION)],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions="Use the v2 API.")],
        gate_decisions=None,
    )
    result, _ = await run_standard(fakes, "run-ask-teardown", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    watched = {PREPARE_WORKSPACE, SAVE_SESSION, TEARDOWN_WORKSPACE, RESTORE_SESSION, RECORD_RUN_SLOT, AGENT_STEP}
    calls = [(n, spec) for n, spec in fakes.calls if n in watched]
    asked = next(i for i, (n, spec) in enumerate(calls) if n == AGENT_STEP and spec.prompt_name == "implement")
    resumed = next(i for i, (n, spec) in enumerate(calls) if n == AGENT_STEP and spec.resume_session_id == "s-1")
    names = [n if n != AGENT_STEP else spec.prompt_name for n, spec in calls[asked : resumed + 1]]
    assert names == [
        "implement",  # asks, in session s-1
        RECORD_RUN_SLOT,  # gives the slot back,
        SAVE_SESSION,  # saves s-1 and tears the workspace down: the question's wait holds nothing
        TEARDOWN_WORKSPACE,
        RECORD_RUN_SLOT,  # the `answer` session asks for a slot like any work, in a fresh workspace with s-1
        PREPARE_WORKSPACE,
        RESTORE_SESSION,
        "answer",  # it answers the gate: s-1 resumes at once, in its workspace
        "implement",
    ]
    (restored,) = fakes.of(RESTORE_SESSION)
    assert (restored.session_id, restored.key) == ("s-1", "runs/run-1/sessions/s-1.jsonl")


async def test_a_question_asked_with_uncommitted_changes_keeps_the_workspace_through_the_wait() -> None:
    thread = [_mention(41, "v2, please")]
    fakes = FakeActivities(
        implement_script=[blocked(QUESTION)],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions="Use the v2 API.")],
        gate_decisions=None,
        checkpoints=[CheckpointResult(dirty=[REPO])],  # the session edited files and asked before committing
    )
    result, _ = await run_standard(fakes, "run-ask-dirty", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    watched = {CHECKPOINT, PREPARE_WORKSPACE, SAVE_SESSION, TEARDOWN_WORKSPACE, RESTORE_SESSION, AGENT_STEP}
    calls = [(n, spec) for n, spec in fakes.calls if n in watched]
    asked = next(i for i, (n, spec) in enumerate(calls) if n == AGENT_STEP and spec.prompt_name == "implement")
    resumed = next(i for i, (n, spec) in enumerate(calls) if n == AGENT_STEP and spec.resume_session_id == "s-1")
    names = [n if n != AGENT_STEP else spec.prompt_name for n, spec in calls[asked : resumed + 1]]
    assert names == ["implement", CHECKPOINT, "answer", CHECKPOINT, "implement"]  # no teardown: the edits stay
    assert len(fakes.of(PREPARE_WORKSPACE)) == 1
    _, read_only = fakes.of(CHECKPOINT)[:2]  # the answer's: only what it changed since its start counts
    assert (read_only.read_only, read_only.since, read_only.since_trees) == (True, {REPO: "start"}, {REPO: "tree"})


async def test_an_answer_that_changed_the_workspace_is_refused_and_the_next_mention_is_answered() -> None:
    first, second = _mention(41, "v2, and fix the typo while you are there"), _mention(42, "v2, please")
    outside = {REPO: ["README.md"]}
    refused = answer("continue", reply="Done, and fixed it.", instructions="Use the v2 API.")
    fakes = FakeActivities(
        implement_script=[blocked(QUESTION)],
        issue_answers=[[first], [second]],
        comments=[first, second],
        answers=[
            refused.model_copy(update={"outputs": {**refused.outputs, "step_id": "step-answer"}}),
            answer("continue", instructions="Use the v2 API."),
        ],
        gate_decisions=None,
        changed_read_only=[outside],
    )
    result, _ = await run_standard(fakes, "run-ask-refused", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    (corrected,) = fakes.of(RECORD_STEP_OUTCOME)
    assert (corrected.step_id, corrected.outcome) == ("step-answer", StepOutcome.FAILED_ERROR)
    assert corrected.outputs["outside_paths"] == outside
    assert fakes.of(POST_REPLIES) == []  # the refused answer's reply is not posted
    assert len(_sessions(fakes, "answer")) == TWICE  # its decision did not count: the next mention answered
    (answered,) = fakes.gates(RECORD_GATE_ANSWERED)
    assert answered.decision == "approve"


async def test_ask_posts_its_reply_and_waits_again_then_stop_ends_the_run() -> None:
    first, second = _mention(41, "v1?"), _mention(42, "stop, we drop this")
    fakes = FakeActivities(
        implement_script=[blocked(QUESTION)],
        issue_answers=[[first], [second]],
        comments=[first, second],
        answers=[answer("ask", reply="v1 is deprecated: v1 anyway?"), answer("stop")],
        gate_decisions=None,
    )
    result, _ = await run_standard(fakes, "run-ask-stop", issue_run_input())

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert QUESTION in result.summary
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN
    assert len(_sessions(fakes, "answer")) == TWICE  # one per wait that found new comments
    (posted,) = fakes.of(POST_REPLIES)
    assert [(r.comment_id, r.body) for r in posted.replies] == [(42, "v1 is deprecated: v1 anyway?")]
    assert [w.handled for w in fakes.of(WAIT_FOR_ANSWER)] == [[], [41, 42]]
    (answered,) = fakes.gates(RECORD_GATE_ANSWERED)
    assert answered.decision == "reject"
    assert len(_sessions(fakes, "implement")) == 1  # never resumed


async def test_fact_gate_wins_over_the_issue() -> None:
    fakes = FakeActivities(implement_script=[blocked(QUESTION)], gate_decisions=None)  # nobody answers on the issue
    async with started_standard(fakes, "run-ask-gate", issue_run_input()) as (_, handle):
        # the gate is open, and the issue is watched meanwhile
        status = await until_status(handle, lambda s: s.gate is not None and bool(fakes.of(WAIT_FOR_ANSWER)))
        assert status.gate is not None
        gate = status.gate
        await answer_gate(handle, gate.gate_id, GateDecision.APPROVE, "v2")
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.SUCCEEDED
    assert _sessions(fakes, "answer") == []
    assert len(fakes.of(WAIT_FOR_ANSWER)) == 1
    _, resumed = _sessions(fakes, "implement")
    assert (resumed.resume_session_id, "v2" in resumed.context) == ("s-1", True)


async def test_an_action_gate_asks_for_the_steps_and_its_done_resumes_the_session_then_closes_the_task() -> None:
    steps = "Add the secret `DEPLOY_KEY` to the repository's Actions secrets."
    thread = [_mention(41, "done, it is named DEPLOY_KEY_2")]
    fakes = FakeActivities(
        implement_script=[blocked(action=steps, blocker="no deploy key")],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions="It is named DEPLOY_KEY_2.")],
        gate_decisions=None,
        changed=False,  # the person did the work: nothing is left to change in the repositories
    )
    result, _ = await run_standard(fakes, "run-ask-action", issue_run_input())

    (gate,) = fakes.gates(RECORD_GATE_OPENED)
    assert (gate.details["human_need"], gate.details["action"]) == ("action", steps)
    assert "question" not in gate.details
    opened = next(r for r in fakes.of(REPORT_STATUS) if r.event == "gate_opened")
    assert f"needs a person to do this:\n\n> {steps}" in opened.detail
    assert "Once it is done, say so by mentioning @sofact-dev" in opened.detail
    assert "choose **Done** in fact's inbox (or **Stop** to end the run)." in opened.detail
    assert "approve" not in opened.detail.lower()
    (session,) = _sessions(fakes, "answer")
    assert steps in session.context
    assert "human_need: action" in session.context
    _, resumed = _sessions(fakes, "implement")
    assert resumed.resume_session_id == "s-1"
    assert "## A person did what you asked" in resumed.context
    assert "It is named DEPLOY_KEY_2." in resumed.context
    # no change after the person's Done: the run ends `nothing_to_do` and closes the task
    assert result.outcome == RunOutcome.NOTHING_TO_DO
    assert result.summary == "implement done"  # the resumed session's summary
    assert _events(fakes)[-1] == "nothing_to_do"
