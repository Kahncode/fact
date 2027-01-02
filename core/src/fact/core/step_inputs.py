"""
The inputs of the step activities: an agent, shell or script step, and a person's instructions to a running session.

With what a step reports (its outcome, or a notice for a person) and the failed steps' logs a fix session reads.

Small, frozen and JSON-serializable; the activities are named in `fact.core.activity_contract`.
"""

from datetime import datetime
from typing import Any, Literal

from fact.core.conversation import StepInstruction
from fact.core.enums import NotificationSeverity, StepOutcome
from fact.core.harness_spec import ENV_NAME, Harness, Secret
from fact.core.notices import NotificationChat, NotificationIcon
from fact.core.turn_timings import TurnTimings
from fact.core.types import Task, WorkspaceHandle
from pydantic import BaseModel, ConfigDict, Field

# `fact_check` is the framework's: `fact.sdk.check` on the home repository's `.fact/`, added when the change touches it
Check = Literal["lint", "test", "build", "setup", "fact_check"]


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class AgentStepInput(_Input):
    run_id: str
    stage_id: str
    attempt: int
    handle: WorkspaceHandle
    task: Task
    prompt_name: str  # `.fact/prompts/<prompt_name>.md` in the home repository
    context: str = ""  # `$context` in the prompt, such as failing check output
    # what the session runs with (`fact.sdk.harness`): its command, environment (secrets by name, never their values),
    # arguments, model, tools and capabilities, the step's own, else its workflow's, else the SDK's default
    harness: Harness
    max_turns: int | None = None  # None: the harness's own limit
    timeout_s: float | None = None  # the worker stops the session there, before the activity's timeout; None: never
    max_continuations: int = 0  # how many times the step resumes its session past a limit (`fact.core.step_limits`)
    limits_reached: list[str] = Field(default_factory=list)  # the limits its earlier stretches reached, oldest first
    permission_mode: str | None = None  # None: the harness's default
    home_repo: str | None = None  # full name in `handle.repos` holding `.fact/`; None: the first repository
    resume_session_id: str | None = None  # resume this session with the resume prompt; `context` says why
    handoff_run_id: str | None = None  # the run whose handoff note goes in the task block; None: no note
    writes: bool = True  # False: a branch head the session moved is a warning on its step (`Agent(writes=False)`)
    # with `resume_session_id`: `context` is the resumed session's prompt as is (a person's message in an interactive
    # step), not the resume prompt
    message: bool = False
    # properties added to the prompt's answer schema, as its `.schema.json` would (an interactive step's `reply` and
    # `output`): `{"properties": {...}, "required": [...], "$defs": {...}}`
    output_schema: dict[str, Any] | None = None
    # when the person's message was taken (workflow time): the step logs how long it took to its first answer
    message_at: datetime | None = None
    # an interactive turn on a harness declaring `live_session`: keep the agent alive this long after the turn (the
    # step's `idle_stop`), for the next turn to reach (`HarnessRequest.keep_alive_s`); None: a batch session
    keep_alive_s: float | None = None
    # the prompt and its schema come from the built-in workflows' `.fact/prompts/` at the worker's own factory SHA, never
    # from the workspace: a built-in run works on its project's repository
    factory_prompts: bool = False
    # the session takes a person's instructions while it runs (a harness declaring `steer`, never an interactive
    # turn): the runner gives the harness `FACT_HARNESS_STEERING`, which `deliver_steering` appends to
    steering: bool = False
    # every instruction a person gave that this session gets in its context (`fact.core.conversation`), oldest first:
    # the step records them on its row (`steps.instructions`)
    instructions: list[StepInstruction] = Field(default_factory=list)
    # an interactive turn on a harness declaring `instructions`: the context its prompt is rendered with, as a new
    # session's, given to the harness as the request's `instructions` on every turn; `context` is then the person's
    # message as they wrote it, the whole prompt. None: the prompt holds everything, as for any other step
    instructions_context: str | None = None

    @property
    def chats(self) -> bool:
        """Whether a person talks with the session: an interactive step's turn, or its agent started ahead of one."""
        return self.output_schema is not None or self.keep_alive_s is not None


class HasSecretInput(_Input):
    """Whether the machine holding `handle` holds the secret `name` (`has_secret`): yes or no, never its value."""

    run_id: str
    handle: WorkspaceHandle
    name: str = Field(pattern=ENV_NAME)


class CanUseHarnessInput(_Input):
    """Whether the machine holding `handle` can run `harness` (`can_use_harness`): its CLI there, and a sign-in."""

    run_id: str
    handle: WorkspaceHandle
    harness: Harness


class DeliverSteeringInput(_Input):
    """A person's instruction for the running session of agent step `stage_id` at `attempt` (`deliver_steering`)."""

    run_id: str
    handle: WorkspaceHandle
    stage_id: str
    attempt: int
    steering_id: str
    text: str  # the user message the session gets, as it is


class SteeringDeliveredInput(_Input):
    """Which instructions the session of agent step `stage_id` at `attempt` took (`steering_delivered`)."""

    run_id: str
    handle: WorkspaceHandle
    stage_id: str
    attempt: int


class StepInstructionsInput(_Input):
    """
    Every instruction an agent step's session received, its context's and those delivered while it ran, oldest first.

    The workflow records them on the step's row (`steps.instructions`) once the step ended, replacing the ones the step
    recorded at its start (`AgentStepInput.instructions`). `step_id` is the row (`StepResult.step_id`).
    """

    run_id: str
    step_id: str
    instructions: list[StepInstruction]


class ShellStepInput(_Input):
    run_id: str
    stage_id: str
    attempt: int
    handle: WorkspaceHandle
    repo: str  # full name, a key of `handle.repos`
    check: Check
    timeout_s: float = 900.0  # for the whole check, all commands together: the worker stops it there
    # commit what the check changed in the clone (a lint that fixes) with this message, whatever its outcome; "": never
    commit_message: str = ""


class ScriptStepInput(_Input):
    """
    A project `Script` step: run `argv` in the runner by the step protocol (`script-steps.md`, Step protocol).

    `repo` is the clone it runs in (a key of `handle.repos`); None runs it without a checkout, in the step's own
    folder of the workspace. `input` is the step's input as JSON data, written to the file `FACT_INPUT` names.
    `project` and `task` are the run's, filled by the SDK and never by the workflow: with the run, stage and attempt
    they make the run context the worker writes to the file `FACT_CONTEXT` names (`fact.core.step_protocol`).
    `env` is what the command alone gets beside the protocol's variables: a secret by its name, never its value, which
    the runner fills in when it starts the command (`fact.worker.secrets`).
    """

    run_id: str
    stage_id: str
    attempt: int
    project: str
    task: Task
    handle: WorkspaceHandle
    argv: list[str] = Field(min_length=1)
    env: dict[str, str | Secret] = Field(default_factory=dict)
    input: dict[str, Any] = Field(default_factory=dict)
    repo: str | None = None
    timeout_s: float = 900.0
    wants_result: bool = True  # the step declares an output: a pass without a result in `FACT_RESULT` fails
    name: str | None = None  # the step's name in the UI: its label
    writes: bool = True  # False: a branch head the script moved is a warning on its step (`Script(writes=False)`)
    dry: bool = False  # a dry run's `Script(external=True, dry="self")`: `dry: true` in its run context


class FailureLogsInput(_Input):
    """The whole logs of what failed (artifact keys: a check's step, a CI job), to write in the workspace for a fix."""

    run_id: str
    handle: WorkspaceHandle
    logs: list[str]


class StepOutcomeInput(_Input):
    """
    The workflow corrects what a step activity reported, after the step ended.

    A `Script` whose result does not match its output, or the tasks applying a proposal filed (`outputs.tasks`). `step_id` is the step's row (`StepResult.step_id`); `outputs` replace the row's, `error` saying why.
    Without `outcome` the row keeps its own. An interactive turn's `timings` join the outputs (`outputs.timings`) and
    are logged as one `interactive_turn_timing` event with the run's `project` (`fact.core.turn_timings`).
    `changes_ref`: a writing step's `changes.json`, what its commits changed (`fact.sdk.checkpoints`), its outputs then
    holding the counts alone; None leaves the row's.
    """

    run_id: str
    step_id: str
    outcome: StepOutcome | None = None
    outputs: dict[str, Any] = Field(default_factory=dict)
    changes_ref: str | None = None
    timings: TurnTimings | None = None
    project: str | None = None  # the run's, for the timing event


class StepNotice(_Input):
    """A notification a workflow (`self.notify`) or a step of it (a `Script`'s `notify` event) sends a person."""

    title: str = Field(min_length=1, max_length=300)
    body: str = ""
    link: str | None = None  # None: the run's page
    severity: NotificationSeverity = NotificationSeverity.INFO
    icon: NotificationIcon | None = None  # None: its severity's
    chat: NotificationChat | None = None  # a button starting a planning chat
