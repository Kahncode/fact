"""
What the agent asks in a chat (`docs/spec/planning-sessions.md`, What the agent asks): open on the session, then answered.

A turn's `questions` stay on the session's status and on its message until the person's next message, over a worker's
restart; the commit waits for them. The answers go back as one message, the agent's next prompt.
"""

import pytest
from fact.core.chat_questions import QuestionAnswer, answers_text
from fact.core.conversation import AuthorType
from fact.core.gates import SEND_MESSAGE, SessionAction, SessionActionType
from plan_env import PROPOSAL, Plan, Planner, _act, _start, _waiting
from standard_fakes import FakeActivities
from standard_harness import workers
from standard_inputs import run_input
from temporal_env import terminate_if_running, time_skipping_env
from temporalio.client import WorkflowUpdateFailedError

ASKED = {
    "text": "Which storage?",
    "options": [
        {"label": "Postgres", "meaning": "What the API has.", "recommended": True},
        {"label": "SQLite", "meaning": "A file.", "recommended": False},
    ],
    "several": False,
}
INVALID = {"text": "Which cache?", "options": [{"label": "None", "meaning": "No cache."}]}


async def test_questions_stay_open_until_the_message_that_answers_them_and_hold_the_commit() -> None:
    turns = [
        {"reply": "One thing.", "questions": [ASKED], "output": PROPOSAL, "plan_complete": True},
        {"reply": "Another.", "questions": [INVALID], "plan_complete": False},
        {"reply": "Complete.", "plan_complete": True},
    ]
    planner = Planner(turns, [])
    answers = [QuestionAnswer(question=ASKED["text"], chosen=["Postgres"])]
    env = await time_skipping_env()
    # without a cache the worker replays the run's history at each task, as a restarted one does
    async with workers(env.client, FakeActivities(), Plan, real=planner.real(), cached=False):
        handle = await _start(env, run_input(), "run-questions")
        try:
            asking = await _waiting(handle, 1)
            with pytest.raises(WorkflowUpdateFailedError) as refused:
                await _act(handle, SessionActionType.COMMIT)
            action = SessionAction(
                action=SessionActionType.SEND, text=answers_text(answers), author="Ada", answers=answers
            )
            await handle.execute_update(SEND_MESSAGE, action)
            answered = await _waiting(handle, 2)
            await _act(handle, SessionActionType.SEND, "Go on")
            complete = await _waiting(handle, 3)
        finally:
            await terminate_if_running(handle)

    assert [q.model_dump() for q in asking.questions] == [ASKED]
    assert (asking.plan_complete, asking.can_commit) == (True, False)
    assert "asked a question" in str(refused.value.cause)
    assert planner.turns[1].context == "Question: Which storage?\nAnswer: Postgres"
    assert answered.questions == []  # the invalid one is not shown: both sides are told
    assert "2 to 4 options" in planner.turns[2].context
    assert any(m.author_type == AuthorType.FACT and "2 to 4 options" in m.body for m in planner.messages)
    assert complete.can_commit
    opening, person = planner.messages[:2]
    assert (opening.body, opening.questions) == ("One thing.", asking.questions)
    assert (person.author_type, person.answers) == (AuthorType.PERSON, answers)
