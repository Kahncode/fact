"""
Follow-ups: the work an agent session leaves for later, which fact files as one idea issue at the end of the run.

The sessions that implement, fix or rework answer `follow_ups` (their `.fact/prompts/<name>.schema.json`): each a
`FollowUp`, a title and a markdown body, with no status and no label, so an agent cannot express anything but an idea:
only a person (or the planning workflow) plans the work. The run keeps them (`fact.sdk.pull_requests.remember`) and the
framework's `follow_ups` step (`fact.sdk.follow_ups`) first checks them against the project's open tasks
(`read_open_tasks`, from the API's mirror) in a read-only `dedupe` session, which answers per follow-up `new`,
`adds_to` an open idea or `covered` by an open task. The `file_follow_ups` control activity then writes what it
decided: the new ones as one `fact:idea` task, a `Proposal` of one idea, idempotent by the proposal's marker, so a
retry creates nothing twice, with one `task_filed` notification for a person to triage in the Inbox; each `adds_to` as
a section appended to that idea's body (`FollowUpAppend`, idempotent by its marker); the covered ones only listed.
Nothing an agent files is started.

The same sessions answer `human_actions`: each a `HumanAction`, a title and a markdown body, a step only a person can
take for the task's result to work. The `dedupe` session checks them too (`new` or `covered`, never `adds_to`), against
every open task, human tasks included, and `file_follow_ups` files each new one as its own human task (`type:human`,
`fact:needs-human`), blocked by the run's task, in the same proposal as the idea and idempotent by its marker. A human
task sends no `task_filed`: its `task_held` tells the person once it is due.
"""

from typing import Literal

from fact.core.proposal import Proposal
from pydantic import BaseModel, ConfigDict, Field, model_validator

OpenTaskState = Literal["idea", "planned", "ready", "human"]


class FollowUp(BaseModel):
    """One piece of work an agent leaves behind: a title and its body, a section of the run's one follow-up idea."""

    model_config = ConfigDict(frozen=True, extra="forbid")  # a `status` or `labels` is refused, never downgraded

    title: str = Field(min_length=1, max_length=256)
    # markdown, for a person who does not know that code: the area, what a person notices, why it matters, then the
    # technical detail (files, the proposed change, which existing lines or code it would replace or remove)
    body: str = ""


class HumanAction(BaseModel):
    """A step only a person can take for the task's result to work: a title and its body, filed as a human task."""

    model_config = ConfigDict(frozen=True, extra="forbid")  # a `status` or `labels` is refused: fact sets its labels

    title: str = Field(min_length=1, max_length=256)
    # markdown, for a person who did not follow the run: the exact page, setting or command, and how to check it worked
    body: str = ""


class OpenTask(BaseModel):
    """
    One open task of the project, from the API's mirror, as the `dedupe` session reads it.

    `state` comes from its `fact:*` label; `body_start` is the start of its body, `body_cut` whether the body goes on.
    """

    model_config = ConfigDict(frozen=True)

    key: str
    title: str
    state: OpenTaskState
    body_start: str = ""
    body_cut: bool = False


class OpenTasksInput(BaseModel):
    """`read_open_tasks`: the project's open ideas, planned, ready and human tasks, for the run's `dedupe` session."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str


class OpenTasks(BaseModel):
    """The open tasks, most recently updated first; `omitted` counts those left out past the API's limit."""

    model_config = ConfigDict(frozen=True)

    tasks: list[OpenTask] = Field(default_factory=list)
    omitted: int = 0


class FollowUpAppend(BaseModel):
    """
    A follow-up the `dedupe` session found `adds_to` the open idea `key`: `section` is appended to its body, once.

    `section` ends with `marker` (`<!-- fact:follow-up <run id>/<n> -->`): an idea whose body holds it already has it.
    """

    model_config = ConfigDict(frozen=True)

    key: str
    title: str  # the follow-up's
    marker: str
    section: str


class CoveredFollowUp(BaseModel):
    """A follow-up (or human action) the `dedupe` session found `covered` by the open task `key`, and why: not filed."""

    model_config = ConfigDict(frozen=True)

    title: str
    key: str
    why: str = ""


class FileFollowUpsInput(BaseModel):
    """
    The `follow_ups` step: write `proposal` (the run's one idea, and its human tasks) and `appends` to the task source.

    `proposal` holds at most one idea, every new follow-up, and one human task per new human action. It is `None` when
    nothing is new (each was appended to an idea or covered) or when the run kept none but some answers were refused:
    the step only lists them. `covered_actions` are the human actions an open task already covers, `rejected_actions`
    the answers that were not valid human actions. `appends` are sections to add to open ideas' bodies,
    `covered` the follow-ups an open task already covers, listed and not filed. `rejected` are the answers that were
    not valid follow-ups (a `status`, `labels`, an unknown field): the step lists them with a warning. `dedupe_warning`
    says why the `dedupe` session's answer was not used, or which of its decisions were refused: also a warning.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str
    stage_id: str
    attempt: int
    proposal: Proposal | None = None
    appends: list[FollowUpAppend] = Field(default_factory=list)
    covered: list[CoveredFollowUp] = Field(default_factory=list)
    rejected: list[str] = Field(default_factory=list)
    covered_actions: list[CoveredFollowUp] = Field(default_factory=list)
    rejected_actions: list[str] = Field(default_factory=list)
    dedupe_warning: str | None = None

    @model_validator(mode="after")
    def _one_idea(self) -> FileFollowUpsInput:
        """Refuse a proposal but at most one idea and human tasks, with no edit: a run files at most one idea."""
        proposal = self.proposal
        if proposal is None:
            return self
        ideas = [task for task in proposal.create if task.idea]
        others = [task for task in proposal.create if not task.idea and not task.human]
        if proposal.edit or not proposal.create or len(ideas) > 1 or others:
            msg = (
                "follow-ups create at most one idea task and human tasks: never a planned or ready task, never an edit"
            )
            raise ValueError(msg)
        return self


class FileFollowUpsResult(BaseModel):
    """The follow-up idea's and human tasks' keys by ref, the ideas a section was appended to, the step's warning."""

    model_config = ConfigDict(frozen=True)

    created: dict[str, str] = Field(default_factory=dict)
    appended: list[str] = Field(default_factory=list)
    warning: str | None = None
