"""
The step protocol: how a project `Script` step talks to fact (`worker/README.md`, Step protocol).

Part of fact's version: `fact.sdk.api_snapshot` holds `contract()`, so changing it moves the version like the SDK.
The worker runs scripts by it (`fact.worker.step_protocol`, `fact.worker.activities.script`).
"""

from typing import Any

from fact.core.activity_inputs import StepNotice
from fact.core.types import RunOutput

INPUT_ENV = "FACT_INPUT"  # a JSON file holding the step's input
RESULT_ENV = "FACT_RESULT"  # where the script writes its JSON result, validated against the step's output model
EVENTS_ENV = "FACT_EVENTS"  # an append-only JSON-lines file: outputs, notifications and progress
PASSED_EXIT = 0
NEEDS_HUMAN_EXIT = 2  # any other exit code: the step failed
# `{"output": {"output_type": "deployment", "url": "..."}}`: a run output, `key` defaults to `output_type`
OUTPUT_EVENT = "output"
NOTIFY_EVENT = "notify"  # `{"notify": {"title": "...", "body": "...", "link": "..."}}`: a notification
PROGRESS_EVENT = "progress"  # `{"progress": "..."}`: a line for the step's log


def contract() -> dict[str, Any]:
    """Return the protocol as data, for the SDK API snapshot."""
    return {
        "env": [INPUT_ENV, RESULT_ENV, EVENTS_ENV],
        "exit_codes": {"passed": PASSED_EXIT, "needs_human": NEEDS_HUMAN_EXIT},
        "events": {
            OUTPUT_EVENT: RunOutput.model_json_schema(),
            NOTIFY_EVENT: StepNotice.model_json_schema(),
            PROGRESS_EVENT: {"type": "string"},
        },
    }
