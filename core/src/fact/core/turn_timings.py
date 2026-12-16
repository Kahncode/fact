"""
How long each phase of an interactive turn took, from the person's message: stored on the turn's agent step.

`docs/spec/planning-sessions.md`, Interactive sessions resume fast, sets the targets: a warm turn adds about 2 s to the
model's time, a cold resume reaches its first token within 10 s. The workflow measures the phases it runs (the slot,
the workspace, the restored session, the checkpoint and the total, `fact.sdk.turn_clock`); the agent step those of
its harness (its start, the request to the first token, the model's time, `fact.worker.turn_timing`). The step's
`outputs.timings` holds them all (`record_step_outcome`), which also logs them as one `interactive_turn_timing`
event. A phase that did not apply to the turn (no slot wait, a workspace already there) is left out.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

TIMINGS_KEY = "timings"  # the agent step's output holding them
TIMING_EVENT = "interactive_turn_timing"  # the log event, one per turn


class TurnStart(StrEnum):
    """How a turn's agent started."""

    WARM = "warm"  # the session's live process was reused
    COLD_START = "cold_start"  # a new session
    COLD_RESUME = "cold_resume"  # a session resumed in a new process: a resumed draft, a restarted live process


class TurnTimings(BaseModel):
    """
    An interactive turn's phases, in milliseconds; None for a phase that did not apply (or was not measured).

    `workspace_ms` is the fresh workspace's preparation (and setup), `container_start_ms` its container's start within
    it (`docker`); `agent_start_ms` is from the agent step's start to the request reaching the model (the harness and
    the agent starting), `first_token_ms` from that request to the first token. `total_ms` is from the person's
    message to the end of the turn's checkpoint (and check).
    """

    model_config = ConfigDict(extra="forbid")

    start_type: TurnStart
    slot_wait_ms: int | None = None
    workspace_ms: int | None = None
    container_start_ms: int | None = None
    restore_ms: int | None = None
    agent_start_ms: int | None = None
    first_token_ms: int | None = None
    model_ms: int | None = None
    checkpoint_ms: int | None = None
    total_ms: int | None = None
