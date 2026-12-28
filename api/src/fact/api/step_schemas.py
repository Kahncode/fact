"""Request and response models for a run's steps."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from fact.api.stored_outcomes import StoredStepOutcome
from fact.core.conversation import StepInstruction
from fact.core.enums import StepExecutor, StepOutcome, StepStatus
from fact.core.served_models import ServedModel
from pydantic import BaseModel, ConfigDict, Field


class StepCreate(BaseModel):
    stage_id: str
    name: str | None = Field(default=None, max_length=100)
    executor: StepExecutor
    attempt: int = Field(default=1, ge=1)
    queued_at: datetime | None = None
    started_at: datetime | None = None
    harness: str | None = None
    model: str | None = None
    provider: str | None = Field(default=None, max_length=100)  # who serves the model, when the harness value names one
    # the machine it runs on, a runner's or a job's: with it the step records its run's pool; None: on none, such as a gate
    machine_id: str | None = Field(default=None, max_length=200)


class StepUpdate(BaseModel):
    status: StepStatus | None = None
    outcome: StepOutcome | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    wait_seconds: float | None = Field(default=None, ge=0)
    tokens_in: int | None = Field(default=None, ge=0)
    tokens_out: int | None = Field(default=None, ge=0)
    cache_read_tokens: int | None = Field(default=None, ge=0)
    cache_write_tokens: int | None = Field(default=None, ge=0)
    cost_usd: Decimal | None = Field(default=None, ge=0)  # an explicit null records an unknown cost
    usage_partial: bool | None = None
    turns: int | None = Field(default=None, ge=0)  # agent steps: model calls over the whole session
    peak_context_tokens: int | None = Field(default=None, ge=0)  # agent steps: the input of the largest turn
    # agent steps: what ran behind `harness` and `model`, as the harness reported it
    harness_version: str | None = Field(default=None, max_length=100)
    served_model: str | None = Field(default=None, max_length=100)  # the main one that answered
    served_models: list[ServedModel] | None = None  # each one that answered, with its calls, tokens and cost
    log_ref: str | None = None
    transcript_ref: str | None = None
    changes_ref: str | None = None  # a writing step's `changes.json`: what its commits changed, with the diffs
    inputs: dict[str, Any] | None = None  # what the attempt received, recorded at its start
    # an agent step's: every instruction its session received, oldest first; the list replaces the row's
    instructions: list[StepInstruction] | None = None
    outputs: dict[str, Any] | None = None


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    stage_id: str
    name: str | None
    executor: StepExecutor
    attempt: int
    status: StepStatus
    outcome: StoredStepOutcome | None
    harness: str | None
    model: str | None
    provider: str | None = None  # agent steps: who serves the model, when the step's harness value names one
    harness_version: str | None = None  # agent steps: the harness CLI's version, when it reported one
    served_model: str | None = None  # agent steps: the main model that answered, when the harness reported it
    # agent steps: every model that answered, the main one first, adding up to the step; None: not told apart
    served_models: list[ServedModel] | None = None
    queued_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    wait_seconds: float
    tokens_in: int
    tokens_out: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal | None
    usage_partial: bool
    turns: int | None
    peak_context_tokens: int | None
    log_ref: str | None
    transcript_ref: str | None
    changes_ref: str | None  # a writing step's `changes.json` (files, lines and diffs); None: it changed nothing
    inputs: dict[str, Any] | None  # what the attempt received; None for steps recorded before inputs were
    # an agent step's: every instruction a person gave that its session received, oldest first; None when none
    instructions: list[StepInstruction] | None = None
    outputs: dict[str, Any] | None
