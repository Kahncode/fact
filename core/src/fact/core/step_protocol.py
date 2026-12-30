"""
The step protocol: how a project `Script` step talks to fact (`docs/guides/script-steps.md`, Step protocol).

Part of fact's version: `fact.sdk.api_snapshot` holds `contract()`, so changing it moves the version like the SDK.
The worker runs scripts by it (`fact.worker.step_protocol`, `fact.worker.activities.script`).
"""

from typing import Any

from fact.core.step_inputs import ScriptStepInput, StepNotice
from fact.core.types import RunOutput
from pydantic import BaseModel, ConfigDict, Field

INPUT_ENV = "FACT_INPUT"  # a JSON file holding the step's input
CONTEXT_ENV = "FACT_CONTEXT"  # a JSON file holding the run context (`RunContext`), the framework's, never the input's
RESULT_ENV = "FACT_RESULT"  # where the script writes its JSON result, validated against the step's output model
EVENTS_ENV = "FACT_EVENTS"  # an append-only JSON-lines file: outputs, notifications, progress and model usage
PASSED_EXIT = 0
NEEDS_HUMAN_EXIT = 2  # any other exit code: the step failed
# `{"output": {"output_type": "deployment", "url": "..."}}`: a run output, `key` defaults to `output_type`
OUTPUT_EVENT = "output"
# `{"notify": {"title": "...", "body": "...", "severity": "warning"}}`: a notification (`StepNotice`)
NOTIFY_EVENT = "notify"
PROGRESS_EVENT = "progress"  # `{"progress": "..."}`: a line for the step's log
USAGE_EVENT = "usage"  # `{"usage": {"model": "...", "tokens_in": 1200, "cost_usd": 0.0004}}`: one model call's usage


class ModelCall(BaseModel):
    """
    What one call of a model used, as the script that made it reports it (a `usage` event).

    `tokens_in` is every prompt token, the cache counts part of it, as in `fact.core.types.Usage`. A call without a
    `cost_usd` has an unknown cost, never 0. A field it does not know is refused: a misspelled cost would be lost.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str = Field(min_length=1, max_length=100)  # `steps.served_model`'s length
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class TaskContext(BaseModel):
    """The run's task, as a step sees it: the same fields every agent session's task block shows."""

    model_config = ConfigDict(frozen=True)

    key: str  # such as "gh:owner/repo#12"
    title: str
    labels: list[str] = Field(default_factory=list)
    body: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)


class RunContext(BaseModel):
    """
    The run a `Script` step is part of, in the file `FACT_CONTEXT` names.

    The framework gives it to every step: a step's input holds only its own parameters.
    """

    model_config = ConfigDict(frozen=True)

    run_id: str
    stage_id: str
    attempt: int
    project: str
    task: TaskContext
    # a dry run of an external step (`Script(external=True, dry="self")`): it reaches nothing outside its sandbox
    dry: bool = False


def run_context(spec: ScriptStepInput) -> RunContext:
    """Return the run context of a `Script` step attempt."""
    task = spec.task
    return RunContext(
        run_id=spec.run_id,
        stage_id=spec.stage_id,
        attempt=spec.attempt,
        project=spec.project,
        task=TaskContext(
            key=task.key,
            title=task.title,
            labels=task.labels,
            body=task.body,
            acceptance_criteria=task.acceptance_criteria,
        ),
        dry=spec.dry,
    )


def contract() -> dict[str, Any]:
    """Return the protocol as data, for the SDK API snapshot."""
    return {
        "env": [INPUT_ENV, CONTEXT_ENV, RESULT_ENV, EVENTS_ENV],
        "context": RunContext.model_json_schema(),
        "exit_codes": {"passed": PASSED_EXIT, "needs_human": NEEDS_HUMAN_EXIT},
        "events": {
            OUTPUT_EVENT: RunOutput.model_json_schema(),
            NOTIFY_EVENT: StepNotice.model_json_schema(),
            PROGRESS_EVENT: {"type": "string"},
            USAGE_EVENT: ModelCall.model_json_schema(),
        },
    }
