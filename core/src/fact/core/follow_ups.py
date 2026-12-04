"""
Follow-ups: the work an agent session leaves for later, which fact files as one idea issue at the end of the run.

The sessions that implement, fix or rework answer `follow_ups` (their `.fact/prompts/<name>.schema.json`): each a
`FollowUp`, a title and a markdown body, with no status and no label, so an agent cannot express anything but an idea:
only a person (or the planning workflow) plans the work. The run keeps them (`fact.sdk.pull_requests.remember`) and the
framework's `follow_ups` step (`fact.sdk.follow_ups`) writes them all as one `fact:idea` task, a `Proposal` of one
idea, through the `file_follow_ups` control activity, idempotent by the proposal's marker, so a retry creates nothing
twice, and sends one `task_filed` notification, for a person to triage in the Inbox. Nothing an agent files is started.
"""

from fact.core.proposal import Proposal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class FollowUp(BaseModel):
    """One piece of work an agent leaves behind: a title and its body, a section of the run's one follow-up idea."""

    model_config = ConfigDict(frozen=True, extra="forbid")  # a `status` or `labels` is refused, never downgraded

    title: str = Field(min_length=1, max_length=256)
    # markdown, for a person who does not know that code: the area, what a person notices, why it matters, then the
    # technical detail (files, the proposed change, which existing lines or code it would replace or remove)
    body: str = ""


class FileFollowUpsInput(BaseModel):
    """
    The `follow_ups` step: write `proposal`, one idea holding every follow-up, to the project's task source.

    `proposal` is `None` when the run kept no follow-up but some answers were refused: the step only lists them.
    `rejected` are the answers that were not valid follow-ups (a `status`, `labels`, an unknown field): the step lists
    them with a warning.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    project: str
    stage_id: str
    attempt: int
    proposal: Proposal | None = None
    rejected: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_idea(self) -> FileFollowUpsInput:
        """Refuse a proposal that is not exactly one idea task with no edit: a run files at most one follow-up idea."""
        proposal = self.proposal
        if proposal is not None and (proposal.edit or len(proposal.create) != 1 or not proposal.create[0].idea):
            msg = "follow-ups create exactly one idea task: never a planned or ready task, never more, never an edit"
            raise ValueError(msg)
        return self


class FileFollowUpsResult(BaseModel):
    """The follow-up idea's key by its ref, and the step's warning (`None` when nothing went wrong)."""

    model_config = ConfigDict(frozen=True)

    created: dict[str, str] = Field(default_factory=dict)
    warning: str | None = None
