"""
Follow-ups: the work an agent session leaves for later, which fact files as issues at the end of the run.

The sessions that implement, fix or rework answer `follow_ups` (their `.fact/prompts/<name>.schema.json`): each a
`FollowUp`, `planned` (`fact:planned`, Backlog) or an `idea` (`fact:idea`), never ready, since only a person (or the
planning workflow) approves a plan. The run keeps them (`fact.sdk.pull_requests.remember`) and the framework's
`follow_ups` step (`fact.sdk.follow_ups`) writes them as one `Proposal` through the `file_follow_ups` control
activity, idempotent by the proposal's marker, so a retry creates nothing twice, and sends one `task_filed` notification
per task created, for a person to triage in the Inbox. Nothing an agent files is started.
"""

from typing import Annotated, Literal

from fact.core.proposal import Proposal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

FOLLOW_UP_LABEL_PATTERN = r"^(type|complexity):[A-Za-z0-9._-]+$"
MAX_FOLLOW_UPS = 5  # issues one run creates at most; the rest are listed on the step, not created

type FollowUpStatus = Literal["planned", "idea"]  # no `ready`: an agent never files work the scheduler starts


class FollowUp(BaseModel):
    """One piece of work an agent leaves behind: a planned task or an idea, with its type and complexity labels."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str = Field(min_length=1, max_length=256)
    body: str = ""  # markdown: what and why, and which existing lines or code it would replace or remove
    status: FollowUpStatus = "idea"
    labels: list[Annotated[str, StringConstraints(pattern=FOLLOW_UP_LABEL_PATTERN)]] = Field(default_factory=list)


class FileFollowUpsInput(BaseModel):
    """
    The `follow_ups` step: write `proposal` (planned or idea tasks only) to the project's task source.

    `not_created` are the titles past `MAX_FOLLOW_UPS` and `rejected` the answers that were not valid follow-ups (a
    `ready` status, a label other than `type:*` or `complexity:*`): the step lists both with a warning.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str
    stage_id: str
    attempt: int
    proposal: Proposal
    not_created: list[str] = Field(default_factory=list)
    rejected: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _never_ready(self) -> FileFollowUpsInput:
        """Refuse a proposal that would make a task ready or edit one: follow-ups only create planned tasks or ideas."""
        if self.proposal.edit or any(task.ready for task in self.proposal.create):
            msg = "follow-ups only create planned tasks or ideas: never a ready task, never an edit"
            raise ValueError(msg)
        return self


class FileFollowUpsResult(BaseModel):
    """Each follow-up's key by its ref, and the step's warning (`None` when every follow-up was created)."""

    model_config = ConfigDict(frozen=True)

    created: dict[str, str] = Field(default_factory=dict)
    warning: str | None = None
