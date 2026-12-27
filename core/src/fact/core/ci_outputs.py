"""
What a wait for CI found, as its step's outputs: `wait_for_ci` writes them, and the CI loop decides on them.

The stored JSON holds only what that end of the wait says (`CIOutputs.stored`): a conflict has no `failures`, a green
CI no `pending`. Plain models only, so workflow code (`fact.sdk`) can import this module.
"""

from typing import Any, Self

from fact.core.types import StepResult
from pydantic import BaseModel, ConfigDict, Field


def _absent(value: object) -> bool:
    return not value


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class ApprovalWait(_Model):
    """A check waiting for a person to approve a deployment to `environment`, on the Actions run at `url`."""

    check: str
    environment: str
    url: str


class CIFailure(_Model):
    """A failed check, as a fix session is told of it."""

    name: str
    conclusion: str | None = None
    url: str = ""
    # an Actions job: one a re-run can start again (`fact.sdk.ci_reruns`)
    job_id: int | None = Field(default=None, exclude_if=_absent)
    # who rejected the deployment it waited for: no re-run helps
    rejected: str | None = Field(default=None, exclude_if=_absent)
    log_ref: str | None = Field(default=None, exclude_if=_absent)  # the artifact key of its whole log
    log_excerpt: str = ""  # where its log shows it failed, else the check's own output


class CIOutputs(_Model):
    head_sha: str | None = None
    checks: int | None = None  # how many checks count
    failures: list[CIFailure] = Field(default_factory=list)
    pending: list[str] = Field(default_factory=list)  # the names of the checks still running
    awaiting_approval: list[ApprovalWait] = Field(default_factory=list, exclude_if=_absent)
    conflict: bool = False  # the PR conflicts with its base, so GitHub runs no CI on it
    timed_out: bool = False  # CI never finished
    taken_over: str | None = None  # the PR's head, a commit the run did not push
    author: str | None = None  # who made that commit

    @classmethod
    def of(cls, step: StepResult) -> Self:
        """Read a wait for CI's outputs."""
        return cls.model_validate(step.outputs)

    def stored(self) -> dict[str, Any]:
        """Return the step's outputs: the fields this end of the wait set."""
        return self.model_dump(mode="json", exclude_unset=True)
