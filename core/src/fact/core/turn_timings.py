"""
How long each phase of an interactive turn took, from the person's message: stored on the turn's agent step.

`docs/spec/planning-sessions.md`, Interactive sessions resume fast, sets the targets: a warm turn adds about 2 s to the
model's time, a cold resume reaches its first token within 10 s. The workflow measures the phases it runs (the slot,
the workspace, the restored session, the turn's start, the reply, the checkpoint and the total, `fact.sdk.turn_clock`);
the agent step those of its own and its harness (its start, its inputs, files and command, the request to the first
token, the model's time, its finish, `fact.worker.turn_timing`). The step's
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
    PREPARED = "prepared"  # the first turn took the process a prepared session started (`fact.core.prepared_sessions`)


class TurnTimings(BaseModel):
    """
    An interactive turn's phases, in milliseconds; None for a phase that did not apply (or was not measured).

    fact's part before the model, in order: `save_wait_ms`, the message waiting for the last turn's checkpoint and
    check; `slot_wait_ms`; `workspace_ms`, the fresh workspace's preparation (and setup), `container_start_ms` its
    container's start within it (`docker`); `restore_ms`; `turn_start_ms`, from there to the agent step's call (the
    message recorded, a path limit's heads read); `step_start_ms`, the agent step waiting for a worker; then
    `agent_start_ms`, from the agent step's start to the request reaching the model, made of `inputs_ms` (the prompt
    rendered and the step's inputs recorded), `files_ms` (the request's files written) and `command_ms` (the harness
    command started, up to the request). `first_token_ms` is from that request to the first token, `model_ms` the
    model's time as the harness reports it. fact's part after the model: `finish_ms`, from the harness's end to the
    agent step's (transcripts stored, outcome recorded), and `reply_ms`, from there to the reply recorded.
    `total_ms` is from the person's message to the reply recorded, when the person has the turn back;
    `checkpoint_ms` is the checkpoint and check that run after it, in the background.
    """

    model_config = ConfigDict(extra="forbid")

    start_type: TurnStart
    save_wait_ms: int | None = None
    slot_wait_ms: int | None = None
    workspace_ms: int | None = None
    container_start_ms: int | None = None
    restore_ms: int | None = None
    turn_start_ms: int | None = None
    step_start_ms: int | None = None
    agent_start_ms: int | None = None
    inputs_ms: int | None = None
    files_ms: int | None = None
    command_ms: int | None = None
    first_token_ms: int | None = None
    model_ms: int | None = None
    finish_ms: int | None = None
    reply_ms: int | None = None
    checkpoint_ms: int | None = None
    total_ms: int | None = None
