"""What the agent asks in a chat, as data: the questions refused, and the person's answers as the agent reads them."""

import pytest
from fact.core.chat_questions import ChatQuestion, QuestionAnswer, answers_text
from pydantic import ValidationError

YES = {"label": "Yes", "meaning": "Rename it."}
NO = {"label": "No", "meaning": "Keep it."}


@pytest.mark.parametrize(
    ("question", "why"),
    [
        ({"options": [YES]}, "2 to 4 options"),
        ({"options": [YES, NO, *({"label": str(n), "meaning": ""} for n in range(3))]}, "at most 4"),
        ({"options": [YES, YES]}, "same label"),
        ({"options": [{**YES, "recommended": True}, {**NO, "recommended": True}]}, "recommends one at most"),
        ({"several": True}, "`several`"),
    ],
)
def test_a_question_the_card_cannot_show_is_refused_with_its_reason(question: dict, why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        ChatQuestion.model_validate({"text": "Rename it?", **question})


def test_the_agent_reads_each_question_with_its_answer_and_a_skipped_one_as_not_answered() -> None:
    answers = [
        QuestionAnswer(question="Rename it?", chosen=["Yes"]),
        QuestionAnswer(question="Which pages?", chosen=["Tasks", "Runs"], words="And the Inbox."),
        QuestionAnswer(question="Who reads it?"),
        QuestionAnswer(question="By when?", words=" Friday "),
    ]
    assert answers_text(answers) == (
        "Question: Rename it?\nAnswer: Yes\n\n"
        "Question: Which pages?\nAnswer: Tasks; Runs\nAnd the Inbox.\n\n"
        "Question: Who reads it?\nAnswer: (not answered)\n\n"
        "Question: By when?\nAnswer: Friday"
    )
