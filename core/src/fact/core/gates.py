"""
What a person sends a running workflow, and what it tells them: gates, steering, actions, status and `github_event`.

The actions are an interactive step's (`send_message`: send, edit, and commit for a planning session; apply and finish
for any other).

`github_event` is the signal a webhook delivery sends a run waiting on GitHub.

The handler names are the contract: the API and the CLI call them by name, so they never import `fact.sdk`.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from fact.core.action_steps import ActionProgress
from fact.core.chat_questions import ChatQuestion, QuestionAnswer
from fact.core.conversation import AUTHOR_MAX_CHARS, MESSAGE_MAX_CHARS
from fact.core.enums import StepOutcome
from pydantic import BaseModel, ConfigDict, Field

ANSWER_GATE = "answer_gate"  # update: `GateAnswer` in, nothing out; refused if the gate is not open
STATUS = "status"  # query: `WorkflowStatus`
STEER = "steer"  # signal: a person's instruction (str), as `instruct` without its author; what an older API sends
# signal: a person's instruction (`SteeringInstruction`) for the agent session that is running, else the next one; the
# API sends `steer` instead to a run of a fact version before `INSTRUCT_SINCE`, whose workflow has no such handler
INSTRUCT = "instruct"
INSTRUCT_SINCE = "0.17.1"
# signal: the pool (`fact.core.slot_grants.GrantedPool`) in which `start_next` gave the run asking for a slot one
SLOT_GRANTED = "slot_granted"
GITHUB_EVENT = "github_event"  # signal: `GitHubEvent`, something happened on a PR or issue: a wait on it polls now
# update: `SessionAction` in, `SessionAck` out (None from an older workflow), accepted at once; refused unless an
# interactive step waits for the person, but a `send` while a turn runs is queued as its next message
SEND_MESSAGE = "send_message"
# what a session answers a `change` with once it took one: the API reads it as taken
ALREADY_CHANGES = "this chat already changes files"

# in a gate's `details`: the names its workflow gave its two buttons (`self.gate(..., approve=, decline=)`)
APPROVE_LABEL = "approve_label"
DECLINE_LABEL = "decline_label"

NOTE_MAX_CHARS = 4000
STEER_MAX_CHARS = 8000


class GateDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class GateAnswer(_Model):
    gate_id: str
    decision: GateDecision
    note: str = Field(default="", max_length=NOTE_MAX_CHARS)
    data: dict[str, Any] = Field(default_factory=dict)  # what the gate asks for, such as onboarding's choices


class ProposedAnswer(BaseModel):
    """
    The answer a gate's chat proposes: its decision and the instructions for the run.

    The person edits it and sends it as their own answer, its instructions the answer's note (`GateAnswer.note`), or
    commits it with the plan it goes with (`Proposal.gate_answer`).
    """

    decision: GateDecision = Field(description="`approve` resumes the run with the instructions; `reject` declines")
    instructions: str = Field(
        default="",
        max_length=NOTE_MAX_CHARS,
        description="What the run's next session should do, agreed with the person: the gate's answer, whole",
    )


class OpenGate(_Model):
    gate_id: str
    stage: str  # the gate's stage id, such as `needs_human` or `plan_approval`
    stage_id: str  # the gate's step is this stage, at `attempt`
    attempt: int
    details: dict[str, Any] = Field(default_factory=dict)  # small and JSON-serializable, for the person deciding
    opened_at: datetime


class SteeringInstruction(_Model):
    """What Add instruction sends a run (`instruct`): the text, who sent it and when (the API's clock)."""

    text: str
    author: str = Field(default="", max_length=AUTHOR_MAX_CHARS)
    at: datetime | None = None  # None: when the workflow got it


class SteeringState(StrEnum):
    QUEUED = "queued"  # no agent session has it yet
    DELIVERED = "delivered"  # an agent session has it (`SteeringStatus.delivery` says which)


class SteeringDelivery(StrEnum):
    RUNNING_SESSION = "running_session"  # a user message in the session that was running when it came
    NEXT_SESSION = "next_session"  # at the end of the next session's context


class SteeringStatus(_Model):
    """One instruction a person sent the run (`instruct`, `steer`) and where it is: queued, or delivered to which session."""

    id: str  # unique within the run, in the order they came (`i1`, `i2`, ...)
    text: str
    author: str = ""
    at: datetime
    state: SteeringState = SteeringState.QUEUED
    delivery: SteeringDelivery | None = None  # once delivered
    stage_id: str | None = None  # the step whose session has it, once delivered
    attempt: int | None = None  # that step's attempt, once delivered
    delivered_at: datetime | None = None


class StageOutcome(_Model):
    stage_id: str
    attempt: int
    outcome: StepOutcome


class SessionActionType(StrEnum):
    SEND = "send"  # a message: the agent's next turn answers it
    APPLY = "apply"  # the workflow's apply callable, on the current output; repeatable
    FINISH = "finish"  # end the step: it returns the last output
    EDIT = "edit"  # the person's edit of the current output: it replaces it, and the agent hears of it next turn
    COMMIT = "commit"  # a planning session's Commit plan: land the spec, write the tasks, end the step
    PAUSE = "pause"  # a planning session's run ends `stopped`, keeping its draft; another step takes the long wait
    # the person took an ending that changes files, in a step that discusses first (`Interactive(discusses_first=True)`):
    # its turns may change files from this one on, whose prompt is `text`; the conversation shows `label`
    CHANGE = "change"
    CANCEL = "cancel"  # drop the message queued while a turn runs (`SessionStatus.queued`): it never runs


class SessionAction(_Model):
    """What a person does in an interactive step (`send_message`); a `send` while a turn runs is queued."""

    action: SessionActionType
    text: str = Field(default="", max_length=MESSAGE_MAX_CHARS)  # a `send`'s message
    label: str = Field(default="", max_length=100)  # a `change`'s name, as its button said it
    author: str = Field(default="", max_length=AUTHOR_MAX_CHARS)  # who, as the API knows them
    output: dict[str, Any] | None = None  # an `edit`'s whole new output, as JSON data
    # a `send`'s pick among the step's choices (`fact.core.chat_choices`), from its turn on; None: the chat's current one
    choice: str | None = Field(default=None, max_length=100)
    answers: list[QuestionAnswer] = Field(default_factory=list)  # a `send`'s to the open questions, which `text` says


class SessionState(StrEnum):
    THINKING = "thinking"  # a turn runs
    APPLYING = "applying"  # the apply callable runs
    COMMITTING = "committing"  # the commit runs: the spec lands, then the tasks are written
    WAITING = "waiting"  # waiting for you (the last turn's checkpoint and check may still run: `SessionStatus.saving`)
    STOPPING = "stopping"  # a planning run ends (idle or paused): it saves its draft first


class SessionPhase(StrEnum):
    """Where a turn (`SessionState.THINKING`) is, from the person's message to its end: what the person waits on."""

    WAITING_FOR_SLOT = "waiting_for_slot"  # the run asked its pool for a slot and none is free
    PREPARING_WORKSPACE = "preparing_workspace"  # a fresh workspace is prepared (after a long wait, a resume)
    RESTORING_SESSION = "restoring_session"  # the agent's saved session goes back into the workspace
    STARTING_AGENT = "starting_agent"  # the agent step started: its harness starts
    REQUESTING = "requesting"  # the request went to the model, no token yet (the agent step's heartbeat says)
    ANSWERING = "answering"  # the model's tokens arrive (the agent step's heartbeat says), or the reply is recorded
    # a message waits for the last turn's checkpoint (and its check), which run in the background once its reply is in
    CHECKPOINTING = "checkpointing"


# the agent step's heartbeat details: (progress, session id, phase); the phase is `starting_agent`, `requesting` or
# `answering`, which `GET /runs/{id}/session` reads from the pending agent step while the workflow says `starting_agent`
AGENT_PHASE_DETAIL = 2


def agent_phase(details: Sequence[Any]) -> SessionPhase | None:
    """Return the phase an agent step's heartbeat details report; None for details without one (an older worker)."""
    if len(details) <= AGENT_PHASE_DETAIL:
        return None
    try:
        return SessionPhase(details[AGENT_PHASE_DETAIL])
    except ValueError:
        return None


class QueuedMessage(_Model):
    """A message the person sent while a turn ran: held (one at most) until the turn and its checkpoint end."""

    text: str
    author: str = ""
    at: datetime  # when the workflow took it
    choice: str | None = None  # its own pick (`SessionAction.choice`), applied when its turn starts
    answers: list[QuestionAnswer] = Field(default_factory=list)  # to the questions open when it was sent


class SessionAck(_Model):
    """What `send_message` answers a `send`: whether it was queued behind the running turn, replacing an earlier one."""

    queued: bool = False
    replaced: bool = False  # a message was queued already: this one replaced it


class SessionStatus(_Model):
    """The interactive step a run is in: its state, its last reply and output, and what the person may do."""

    stage_id: str
    state: SessionState
    turns: int = 0  # turns the agent took so far, the opening one included
    reply: str = ""  # the agent's last reply
    output: dict[str, Any] | None = None  # its last structured output, as JSON data; None before the first
    session_id: str | None = None  # the harness session every turn resumes
    can_apply: bool = False  # the step has an apply callable and an output to apply
    applied: dict[str, Any] | None = None  # what the last Apply wrote, as JSON data (a model's result); None before
    conflict: str | None = None  # the last planning checkpoint's merge conflict, left for the agent's next turn
    plan_complete: bool = False  # the agent's last answer said its plan is complete; a person's message clears it
    # a planning session with an output its last answer called complete (or, with a check, whose last check passed):
    # Commit plan (Open PR) is on
    can_commit: bool = False
    commit_error: str | None = None  # why the last commit failed, until the next action; committing again retries
    # a step with a check run after each turn (`Interactive(check=...)`, AI edit's `fact-check`): whether the last one
    # passed, None before the first; Commit (Open PR) is refused until it did
    check_passed: bool | None = None
    check_summary: str | None = None  # what the last check said; None before the first
    phase: SessionPhase | None = None  # while a turn runs (`thinking`): where it is; None otherwise
    joins_turn: bool = False  # no reply yet: a message sent now joins the running turn, the first, never queued
    queued: QueuedMessage | None = None  # the message sent during the turn, its next one; Cancel drops it
    choice: str | None = None  # the step's choice the chat runs on (`Interactive(choices=...)`); None: it offers none
    # the running action's steps (Commit plan, Open PR), or the last one's until the next starts (`fact.core.action_steps`)
    action: ActionProgress | None = None
    # the last turn's checkpoint and check run in the background after its reply: a message is taken, and goes once
    # they ended; Commit (Open PR), Pause, Apply and Finish wait for them
    saving: bool = False
    # what the agent asked and the person has not answered: open until their next message; Commit (Open PR) waits for it
    questions: list[ChatQuestion] = Field(default_factory=list)
    # a step that discusses first has changed nothing yet, and may not before the person's `change`
    discussing: bool = False


class WorkflowStatus(_Model):
    stage: str | None = None  # the stage of the latest step, running or done; None before the first
    attempt: int | None = None
    gate: OpenGate | None = None  # the gate waiting for an answer, if any
    waiting: str | None = None  # why the run waits without a gate, such as waiting for a free slot
    outcomes: list[StageOutcome] = Field(default_factory=list)  # every step that ended, in order
    instructions: list[str] = Field(default_factory=list)  # steering still queued (no session has it), oldest first
    steering: list[SteeringStatus] = Field(
        default_factory=list
    )  # every instruction sent, queued or delivered, in order
    session: SessionStatus | None = None  # the interactive step the run is in, if any


class GitHubEvent(_Model):
    """A webhook delivery about a PR or issue, sent to the runs waiting on it; GitHub stays the state, read at once."""

    repo: str  # `owner/name`
    number: int  # the PR's or the issue's
    event: str = ""  # GitHub's event name, such as `pull_request_review`, for the log


def wake_target(repo: str, number: int) -> str:
    """Return the key a wait and a `GitHubEvent` agree on: the PR or issue, its repository case-insensitive."""
    return f"{repo.lower()}#{number}"
