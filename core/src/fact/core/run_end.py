"""
`RunEnd`: why a run ended `needs_human`, as data: the stage that ended it, its last attempt, its limit and the cause.

A run `failed` by an error of its workflow's code has one too (`RunEndCause.CODE_ERROR`, `fact.sdk.workflow_errors`).

So has one, `failed` or not, that a folded step ended by not passing (`fact.sdk.outcomes.folded_end`): the UI shows it.

The framework's loops fill it when they run out (`fact.sdk.outcomes.needs_human`); the run row stores it and the
held card on Needs you writes its reason from it. A project that ends its run its own way may leave it out.
"""

from fact.core.enums import RunEndCause
from pydantic import BaseModel, ConfigDict, Field


class RunEnd(BaseModel):
    """The stage that ended the run, the attempt number of its last step, its limit of attempts and how it ended."""

    model_config = ConfigDict(frozen=True)

    stage: str = Field(max_length=100)  # the stage id, labelled from the run's manifest
    attempt: int = Field(ge=0)  # the attempt number of the stage's last step (`Run.attempts`); 0 if none ran
    limit: int | None = Field(default=None, ge=0)  # the stage's limit, such as `max_fixes`; None when it has none
    cause: RunEndCause
