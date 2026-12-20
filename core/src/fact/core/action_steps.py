"""
The steps of a session's running action, Commit plan or Open PR (`docs/spec/ui-chats.md`, Actions in the conversation).

The workflow keeps them in its state (`fact.sdk.action_steps`), so they survive a worker restart, and gives them in the
session's status (`SessionStatus.action`). Each change is also recorded as the run's `action` output
(`ACTION_KEY`), so they stay readable once the run ended, and its `prs` let a webhook about one of them wake the run's
wait for its merge (`fact.api.webhooks.wake`).
"""

from datetime import datetime
from enum import StrEnum

from fact.core.types import PRRef
from pydantic import BaseModel, ConfigDict, Field

ACTION_KEY = "action"  # the run output holding the last action's steps (`ActionProgress`)


class ActionStepState(StrEnum):
    PENDING = "pending"  # still to come
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"  # its `error` says why; the action stopped there
    SKIPPED = "skipped"  # not needed, its `result` says why (no spec change: no PR to open)


class ActionStep(BaseModel):
    """One step of an action: what it is, its state, when it started and ended, its result and link, or its error."""

    model_config = ConfigDict(frozen=True)

    step_id: str  # stable within the action: `land`, `open_pr`, `merge`, `tasks` (Commit plan); `save`, `open_pr`
    label: str  # what it does, for a person: "Save the spec"
    state: ActionStepState = ActionStepState.PENDING
    started_at: datetime | None = None
    ended_at: datetime | None = None
    result: str | None = None  # what it did, once passed (or why it was skipped); while running, what it waits on
    url: str | None = None  # where to see it, such as the PR
    error: str | None = None  # why it failed


class ActionProgress(BaseModel):
    """A session's action (`label`, such as Commit plan), its steps in order, and the PRs it opened."""

    model_config = ConfigDict(frozen=True)

    label: str
    started_at: datetime
    ended_at: datetime | None = None
    steps: list[ActionStep] = Field(default_factory=list)
    prs: list[PRRef] = Field(default_factory=list)  # a webhook about one wakes the run (`fact.api.webhooks.wake`)
