"""
What a planning commit does with the session's own tracker task, and the answer a chat proposes for it.

`SubjectFate` is the proposal's `subject` and `TaskAnswer` its `answer` (`docs/spec/planning-sessions.md`, How a chat
on a task ends).

A run waiting at a gate that the commit ends, its task replaced or waiting for the tasks created, is cancelled with one
of `PLAN_STOPS`: its end reports nothing to its task and notifies no one (`fact.sdk.lifecycle`), since the task is
closed already, or must stay released so it starts again once the new tasks are done.
"""

from enum import StrEnum

from fact.core.gates import NOTE_MAX_CHARS, ProposedAnswer
from pydantic import BaseModel, ConfigDict, Field, model_validator


class SubjectFate(StrEnum):
    """What a planning session's commit does with the tracker task the session is on."""

    STAYS = "stays"  # nothing: a hold or a gate stays open, and still waits for its answer
    GOES_ON = "goes_on"  # the proposal's `answer` is given with the commit, such as Reschedule with instructions
    WAITS = "waits"  # it depends on the tasks created, its hold released, a run waiting at a gate ended
    UPDATED = "updated"  # an edit of its key writes its new text and marks it planned or ready; never a started task
    REPLACED = "replaced"  # closed as not planned, linking the tasks created; a gated run stopped, its PRs closed


class AnswerAction(StrEnum):
    """An answer to a held task, as its card gives it: Reschedule, Done or Drop."""

    RESCHEDULE = "reschedule"  # releases the hold, the instructions for its next run
    DONE = "done"  # releases the hold (a human task: closes it as completed)
    DROP = "drop"  # closes it as not planned


class TaskAnswer(BaseModel):
    """The answer a chat on a task proposes for it: the person edits the instructions and sends it in one click."""

    model_config = ConfigDict(frozen=True)

    action: AnswerAction = Field(description="reschedule, done or drop, as the task's card offers them")
    instructions: str = Field(
        default="",
        max_length=NOTE_MAX_CHARS,
        description="What the task's next run should do, agreed with the person, whole: for reschedule (or done)",
    )


class PlanEnding(BaseModel):
    """
    What the API does with a committed plan's task beyond the tracker writes (`fact.api.routers.plan_endings`).

    `run_id` is the committing planning run; `subject`, `answer` and `gate_answer` (a gate's chat's) are its proposal's,
    for the session's own task. `closes` instead: the task is one its proposal closes (`fact.core.plan_closes`).
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    subject: SubjectFate | None = None
    answer: TaskAnswer | None = None
    gate_answer: ProposedAnswer | None = None
    closes: bool = False

    @model_validator(mode="after")
    def _one(self) -> PlanEnding:
        if self.closes == (self.subject is not None):
            msg = "give either the subject of the session's own task, or closes"
            raise ValueError(msg)
        return self


# the stop reasons of a run a plan's commit ends at its gate: its task is replaced, or waits for the tasks created; the
# run's end reports nothing to its task and notifies no one (`fact.sdk.lifecycle`)
REPLACED_STOP = "the task was replaced by a plan"
WAITS_STOP = "the task waits for the tasks a plan created"
PLAN_STOPS = frozenset({REPLACED_STOP, WAITS_STOP})
