"""
The harness protocol: how the runner runs one agent session in the run's sandbox (`harnesses.md`, Harnesses).

A harness is a program: fact starts it through `Runner.exec` in the sandbox and knows nothing else of it. The program
reads its request from the JSON file `FACT_HARNESS_REQUEST` names, appends fact's transcript events to the JSON-lines
file `FACT_HARNESS_EVENTS` names, prints the agent's native output on stdout (kept as the raw transcript, for
debugging) and writes its result to the JSON file `FACT_HARNESS_RESULT` names. How the session ended is a field of the
result from a fixed set (`SessionEnd`), never guessed by the runner from text.

A harness declaring `steer` also gets `FACT_HARNESS_STEERING`: a JSON-lines file of `SteeringMessage`s (a person's
instructions, Add instruction) the runner appends to while the session runs. The harness reads each new complete line
and gives it to the running session as a user message at the earliest point its agent allows; once the agent has it,
the harness writes a `message` event with `role` `user` and the message's `steering_id`, which is how the runner
knows it was delivered. A message the session never took (it ended first) gets no such event.

Part of fact's version: `fact.sdk.api_snapshot` holds `contract()`, so changing it moves the version like the SDK.
The harnesses fact ships implement it in `fact.harness` (`fact-harness <name>`); the worker runs them by it
(`fact.worker.activities.agent`).
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from fact.core.harness_commands import CommandsEvent
from fact.core.harness_notices import BackgroundTask, NoticeSeverity, NoticeType
from fact.core.harness_spec import LOGIN_ENV
from fact.core.served_models import ServedModel
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.types import Usage
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

REQUEST_ENV = "FACT_HARNESS_REQUEST"  # a JSON file holding the `HarnessRequest`
EVENTS_ENV = "FACT_HARNESS_EVENTS"  # an append-only JSON-lines file of `HarnessEvent`s
RESULT_ENV = "FACT_HARNESS_RESULT"  # where the harness writes its `HarnessResult`
# a JSON-lines file of `SteeringMessage`s the runner appends to while the session runs; set only for a session that
# takes a person's instructions (a harness declaring `steer`, never an interactive turn)
STEERING_ENV = "FACT_HARNESS_STEERING"

# How a session ended. `answered`: it gave its structured answer, judged by the step; `no_answer`: it ended without
# one (`turn_limit_reached` when its turn limit cut it short); `credential_error`: the harness's credential is missing
# or refused; `rate_limited`: a usage or rate limit refused it (`limit_resets_at` when known); `interrupted`: it was
# cut short by something other than the agent (the harness stopping), resumed on the next attempt; `error`: anything
# else; `command`: in an interactive turn, the agent ran a command of its own (`/compact`) and the model gave no answer,
# or the harness refused one that does not work in a chat: no failure, its `final_message` is shown as a notice.
SessionEnd = Literal["answered", "command", "no_answer", "credential_error", "rate_limited", "interrupted", "error"]
SESSION_ENDS: tuple[SessionEnd, ...] = (
    "answered",
    "command",
    "no_answer",
    "credential_error",
    "rate_limited",
    "interrupted",
    "error",
)
# The output key an agent step whose session ended `credential_error`, `rate_limited` or `command` carries (its value
# that end; a `command` turn passed, its final message the notice the conversation shows):
# the first pauses the pool until a person fixed the machine (`fact.sdk.runner_configuration`); the second waits for the
# account's reset and resumes the session (`fact.sdk.pool_holds`)
SESSION_END_OUTPUT = "session_end"
# The output key of a `rate_limited` step whose harness gave the limit's reset: when it resets, in ISO 8601
LIMIT_RESETS_OUTPUT = "limit_resets_at"
# with `credential_error`: the names of the secrets the machine lacks, never a value; absent when one was refused
MISSING_SECRETS_OUTPUT = "missing_secrets"
# How the sandbox isolates the session: `none` on the runner's own machine (`local`), `container` on `docker`. A
# harness may pick its defaults from it (Claude Code skips its permission checks only in a container).
Isolation = Literal["none", "container"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class HarnessRequest(_Model):
    """
    One session to run, in the file `FACT_HARNESS_REQUEST` names. The harness runs in the workspace root.

    `working_directory` is the folder the agent CLI starts in, relative to the workspace root (POSIX separators): the
    clone of a workspace's one repository, so the agent loads that repository's own setup (`AGENTS.md`, its settings,
    skills and subagents) as a developer's session does. None starts it in the workspace root. The harness itself stays
    in the root either way, and keeps the session's files there, outside every clone: a harness older than the field
    ignores it and runs as before, never writing them into a clone a checkpoint would commit.

    `answer_schema` is the JSON Schema the session's final answer must match. `tools` are the session's tools in the
    harness's own names and rules (Claude Code's `Read`, `Bash(git:*)`): it has these and nothing else; empty, every
    tool. `arguments` are added to the agent CLI's own. `resume_session_id` resumes that session (its files are back
    where the result that named them said) rather than starting one. `permission_mode` is the harness's own mode
    name, None for its default. `keep_alive_s` (an interactive turn, on a harness declaring `live_session`) asks the
    harness to keep the session's agent alive this long after the turn, for the next turn to reach instead of resuming
    it (`fact.core.live_sessions`); None runs the session as a batch, as every other step does. Either way the result,
    events and session files are the same.

    `instructions` (an interactive turn, on a harness declaring `instructions`) are the rules the agent works by: the
    harness puts them in its agent's system prompt on every turn, and `prompt` is then the person's message exactly as
    they wrote it, so a message starting with `/<name>` runs that command. None: the prompt holds everything.

    `prepare` (a chat prepared ahead of its first message, on a harness declaring `prepare`, with `keep_alive_s`) asks
    the harness to start the session's live agent and leave it waiting, its prompt unused and no model called: the
    first turn of the same launch takes it (`fact.core.prepared_sessions`). It resumes `resume_session_id` when set.
    """

    prompt: str
    answer_schema: dict[str, Any] | None = None
    model: str | None = None  # None: the harness's default
    tools: list[str] = Field(default_factory=list)
    arguments: list[str] = Field(default_factory=list)
    max_turns: int | None = None  # None: the harness's own limit
    resume_session_id: str | None = None
    permission_mode: str | None = None
    isolation: Isolation = "none"
    keep_alive_s: float | None = Field(default=None, gt=0)
    working_directory: str | None = None  # relative to the workspace root; None: the root
    instructions: str | None = None
    prepare: bool = False
    # absolute folders outside `working_directory` the agent may write as it may that one: a chat's `chat-files/`
    writable_folders: list[str] = Field(default_factory=list)


class _Event(_Model):
    at: datetime | None = None  # when the harness saw it


class MessageEvent(_Event):
    """A message of the conversation: the prompt (`user`) or the agent's text (`assistant`)."""

    event: Literal["message"] = "message"
    role: Literal["user", "assistant"]
    text: str
    parent_id: str | None = None  # the tool call a subagent writing it runs under; None: the session's own
    # a `user` message that is a person's instruction delivered to the running session: its `SteeringMessage.id`
    steering_id: str | None = None


class SteeringMessage(_Model):
    """A person's instruction for the running session: one line of the file `FACT_HARNESS_STEERING` names."""

    id: str  # unique within the run; the `message` event that says it was delivered carries it
    text: str  # the user message to send as it is


class TextDeltaEvent(_Event):
    """
    Text the agent is writing, as it comes: appended to the assistant message it grows until that `message` arrives.

    The complete `message` replaces the deltas before it (a reader shows the growing text meanwhile); a harness that
    sends none is read the same way, its messages arriving whole.
    """

    event: Literal["text_delta"] = "text_delta"
    text: str


class ToolCallEvent(_Event):
    event: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    input: dict[str, Any] = Field(default_factory=dict)
    parent_id: str | None = None  # the tool call a subagent making it runs under; None: the session's own


class ToolResultEvent(_Event):
    event: Literal["tool_result"] = "tool_result"
    id: str  # the call's
    output: str = ""
    is_error: bool = False
    parent_id: str | None = None  # the tool call the subagent that made the call runs under; None: the session's own


class UsageEvent(_Event):
    """The session's usage so far, as its messages reported it (`partial`): what a step cut short records."""

    event: Literal["usage"] = "usage"
    usage: Usage


class SessionEvent(_Event):
    """
    The session's id, as soon as it is known: a session cut short by fact's worker is resumed by it.

    `cwd` is the folder the agent runs in (the request's `working_directory`, else the workspace root), when the harness
    knows it: tool paths under it show relative.
    """

    event: Literal["session"] = "session"
    session_id: str
    cwd: str | None = None


class ProgressEvent(_Event):
    """A line for the step's log."""

    event: Literal["progress"] = "progress"
    text: str


class NoticeEvent(_Event):
    """
    Something that happened to the session rather than in its conversation, shown as a row of the transcript.

    `text` says it in a line, for a person to read; a `background_task` notice also carries its task as fields, which
    is what a program reads. An `unknown` notice is a native line the harness neither translates nor drops as noise:
    `native_type` names that line's type (Claude Code's `system/vcs_state_changed`), sent once per type a session.
    """

    event: Literal["notice"] = "notice"
    notice_type: NoticeType
    severity: NoticeSeverity = "info"
    text: str
    native_type: str | None = None  # an `unknown` notice's native line type
    background_task: BackgroundTask | None = None  # a `background_task` notice's task
    parent_id: str | None = None  # the tool call a subagent it happened to runs under; None: the session's own


HarnessEvent = Annotated[
    MessageEvent
    | TextDeltaEvent
    | ToolCallEvent
    | ToolResultEvent
    | UsageEvent
    | SessionEvent
    | ProgressEvent
    | NoticeEvent
    | CommandsEvent,
    Field(discriminator="event"),
]
EVENT_ADAPTER: TypeAdapter[HarnessEvent] = TypeAdapter(HarnessEvent)
EVENT_MODELS: dict[str, type[BaseModel]] = {
    "message": MessageEvent,
    "text_delta": TextDeltaEvent,
    "tool_call": ToolCallEvent,
    "tool_result": ToolResultEvent,
    "usage": UsageEvent,
    "session": SessionEvent,
    "progress": ProgressEvent,
    "notice": NoticeEvent,
    "commands": CommandsEvent,  # what a person can start a message with (`fact.core.harness_commands`)
}


class ToolDenial(_Model):
    """A tool call the harness refused, as nothing could approve it."""

    tool_name: str
    tool_input: dict[str, Any] = Field(default_factory=dict)


class HarnessResult(_Model):
    """
    How the session went, in the file `FACT_HARNESS_RESULT` names.

    `answer` is the structured answer matching the request's schema (validated again by the runner). `session_files`
    are the sandbox paths that hold the session: fact saves them over a long wait and puts them back at the same paths
    before a resume. `usage` covers the whole session, its cost None when the harness reported none. `detail` is the
    harness's own word for how the session stopped, for the step's log. `usage_windows` are the subscription usage
    windows the agent reported, under its provider (`claude`, `codex`), for the runner's usage watch. `harness_version` and
    `served_model` are what actually ran, recorded on the step beside the harness and model asked for; never guessed.
    """

    end: SessionEnd
    answer: dict[str, Any] | None = None
    final_message: str = ""
    session_id: str | None = None
    session_files: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    turn_limit_reached: bool = False
    limit_resets_at: datetime | None = None
    denied_tools: list[ToolDenial] = Field(default_factory=list)
    model_time_ms: float | None = None  # the model's own time over the session, when the harness reports it
    # a live session's turn (`keep_alive_s`): True when its running process took it, False when one started for it;
    # None for a harness that keeps none
    live_reused: bool | None = None
    # and True when that process was started ahead of the session's first turn, by a prepared session
    live_prepared: bool | None = None
    detail: str = ""
    usage_windows: SubscriptionUsage = Field(default_factory=SubscriptionUsage)
    # what ran behind the request's harness and model, as the agent CLI reported them; None when it reported nothing
    harness_version: str | None = None  # the agent CLI's own version (Claude Code's `2.1.331`)
    served_model: str | None = None  # the main model that answered: the most calls, the latest on a tie
    served_models: list[ServedModel] = Field(default_factory=list)  # each one, the main first; empty: not told apart


def parse_event(line: str) -> HarnessEvent:
    """Parse one line of the events file; `ValueError` (a `ValidationError`) when it is no event."""
    return EVENT_ADAPTER.validate_json(line)


def event_line(event: BaseModel) -> str:
    """Render an event as its line of the events file, without the newline."""
    return event.model_dump_json(exclude_none=True)


def contract() -> dict[str, Any]:
    """Return the protocol as data, for the SDK API snapshot."""
    return {
        "env": [REQUEST_ENV, EVENTS_ENV, RESULT_ENV, STEERING_ENV, LOGIN_ENV],
        "request": HarnessRequest.model_json_schema(),
        "steering": SteeringMessage.model_json_schema(),
        "events": {name: model.model_json_schema() for name, model in EVENT_MODELS.items()},
        "result": HarnessResult.model_json_schema(),
        "session_ends": list(SESSION_ENDS),
    }
