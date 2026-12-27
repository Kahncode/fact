"""
A gate's details: what its workflow says to the person deciding, and what the API and the UI read back from its step.

Plain models only, so workflow code (`fact.sdk`) can import this module.
"""

from collections.abc import Mapping
from typing import Any, Self

from fact.core.chat_questions import ChatQuestionOption
from fact.core.ci_outputs import ApprovalWait
from fact.core.enums import HumanNeed
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    ValidationError,
    model_validator,
)


class HeldDeployment(ApprovalWait):
    """A CI job the approved PR at `pr` waits on for a deployment approval."""

    pr: str


class GateDetails(BaseModel):
    """
    What a gate says to the person deciding: small and JSON-serializable, kept on its step (`outputs.details`).

    A project's gate may add keys of its own. One that gives a known key another shape is read without it (such as an
    unknown `human_need`: the gate asks no need), and the value stays in what is stored.
    """

    model_config = ConfigDict(extra="allow")

    summary: str = ""
    human_need: HumanNeed | None = None  # None: a choice (a project's own gate), or a wait for review
    stage: str | None = None  # the stage that needs the person
    action: str | None = None  # the steps to take, for an `action`
    question: str | None = None  # for an `instruction`
    options: list[ChatQuestionOption] = Field(default_factory=list)  # the answers the question offers; none when open
    # the names its workflow gave a choice's two buttons (`self.gate(..., approve=, decline=)`)
    approve_label: str | None = None
    decline_label: str | None = None
    # a wait for review's (`fact.sdk.review_wait`)
    prs: list[str] = Field(default_factory=list)  # their URLs
    pr_heads: list[str] = Field(default_factory=list)  # `fact.core.deployment_approvals.head_key` of each
    awaiting_approval: list[HeldDeployment] = Field(default_factory=list)
    review_event_types: list[str] = Field(default_factory=list)  # the events that ended it, in PR order
    approval_ended_prs: list[str] = Field(default_factory=list)  # `pr_key` of each whose held approval ended

    _malformed: dict[str, Any] = PrivateAttr(default_factory=dict)  # known keys given another shape, as given

    @model_validator(mode="wrap")
    @classmethod
    def _without_malformed(cls, data: Any, handler: ModelWrapValidatorHandler[Self]) -> Self:  # noqa: ANN401 - any input
        try:
            return handler(data)
        except ValidationError as exc:
            if not isinstance(data, Mapping):
                raise
            malformed = {error["loc"][0] for error in exc.errors() if error["loc"]}
            details = handler({key: value for key, value in data.items() if key not in malformed})
            details._malformed = {key: value for key, value in data.items() if key in malformed}  # noqa: SLF001 - its own
            return details

    def stored(self) -> dict[str, Any]:
        """Return the JSON kept on the gate's step: the keys given, no default."""
        given = self.model_dump(mode="json")
        return self._malformed | {key: value for key, value in given.items() if key in self.model_fields_set}


def gate_details(outputs: Mapping[str, Any] | None) -> GateDetails:
    """Read the details a gate's step recorded in its outputs; malformed ones read as empty."""
    details = (outputs or {}).get("details")
    return GateDetails.model_validate(details) if isinstance(details, dict) else GateDetails()
