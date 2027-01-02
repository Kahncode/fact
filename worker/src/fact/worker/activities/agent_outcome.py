"""
An agent step's outcome from its harness's result: how the session ended, then its structured answer.

| End | Outcome |
| --- | --- |
| `answered` | judged by the answer, validated against the step's schema: `done` passes; `nothing_to_do` passes with its `reason` as the summary (`failed_error` without one); else `needs_human` |
| `command` | `passed`, its text the summary, marked `outputs.session_end`: an interactive turn in which the agent ran a command of its own (`/compact`), shown as a notice |
| `no_answer` | `failed_error` |
| `credential_error` | `failed_error`, marked `outputs.session_end`: a runner configuration error, which pauses the pool until a person fixed the machine (`fact.sdk.runner_configuration`) |
| `rate_limited` | `failed_error`, naming the limit and its reset when known, marked `outputs.session_end` (and `limit_resets_at`, when known): the run waits for the reset and resumes the session, counting no failure (`fact.sdk.pool_holds`) |
| `interrupted` | not judged: the activity fails `AGENT_INTERRUPTED`, so the next attempt resumes the session |
| `error` | `failed_error` |

A session stopped at its step's time or turn limit is judged by none of these unless it answered (`reached_limit`): it
ends `stopped_by_monitor`, its `outputs.limit` saying whether the step resumes it (`limited`, `fact.worker.step_limits`).
"""

import json
from datetime import UTC
from typing import Any

import jsonschema
from fact.core.enums import StepOutcome
from fact.core.harness_protocol import LIMIT_RESETS_OUTPUT, SESSION_END_OUTPUT, HarnessResult
from fact.core.payload_text import cut_text
from fact.core.step_inputs import AgentStepInput
from fact.core.step_limits import LIMIT_OUTPUT, LimitReached
from fact.worker.step_limits import session_summary, time_limit, turn_limit

NOTHING_TO_DO = "nothing_to_do"  # the answer's `status` when nothing in the repositories needs changing
type Judged = tuple[StepOutcome, str, dict[str, Any]]  # a step's outcome, summary and outputs

OUTPUTS_MAX_BYTES = 64 * 1024  # outputs travel in the Temporal payload; anything bigger belongs in an artifact


def final_text(text: str) -> str:
    """Return the agent's final text as the step returns it: cut to `OUTPUTS_MAX_BYTES`, saying so, as it travels too."""
    return cut_text(text, OUTPUTS_MAX_BYTES, whole="in the step's transcript")


def denied(result: HarnessResult) -> str:
    """One line naming the tool calls the harness refused, or "" when there were none."""
    if not result.denied_tools:
        return ""
    names = sorted({d.tool_name for d in result.denied_tools})
    return f"{len(result.denied_tools)} tool calls denied ({', '.join(names)})"


def session_lines(result: HarnessResult) -> list[str]:
    """Return the log's lines on how the session ended: its end, then each tool call the harness refused."""
    lines = [f"session ended {result.end}: {result.detail}"]
    lines += [f"permission denied: {d.tool_name} {json.dumps(d.tool_input)[:500]}" for d in result.denied_tools]
    return [*lines, line] if (line := denied(result)) else lines


def limit_summary(result: HarnessResult) -> str:
    """Summary of a session a usage limit refused: a step naming the limit and its reset when known; the run waits."""
    refused = result.usage_windows.used_up()
    when = f" until {result.limit_resets_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC" if result.limit_resets_at else ""
    names = f" ({', '.join(refused)})" if refused else ""
    return f"the usage limit{names} refused the session{when}: {result.final_message}"


def schema_error(answer: dict[str, Any], schema: dict[str, Any] | None) -> str | None:
    """Why the answer does not match the step's schema, or None when it does (or no schema was asked)."""
    if schema is None:
        return None
    error = jsonschema.exceptions.best_match(jsonschema.Draft202012Validator(schema).iter_errors(answer))
    if error is None:
        return None
    where = "/".join(str(p) for p in error.absolute_path) or "the answer"
    return f"the structured answer does not match the schema at {where}: {error.message}"


def _judge_end(result: HarnessResult, schema: dict[str, Any] | None) -> tuple[StepOutcome, str]:  # noqa: PLR0911
    answer = result.answer
    match result.end:
        case "answered" if answer is not None:
            if (error := schema_error(answer, schema)) is not None:
                return StepOutcome.FAILED_ERROR, error
            if answer.get("status") == "done":
                return StepOutcome.PASSED, str(answer.get("summary") or result.final_message)
            if answer.get("status") == NOTHING_TO_DO:  # passed with no change: the steps that need one skip
                reason = answer.get("reason")
                if not isinstance(reason, str) or not reason.strip():
                    return StepOutcome.FAILED_ERROR, "the answer is nothing_to_do without a `reason` saying why"
                return StepOutcome.PASSED, reason.strip()
            return StepOutcome.NEEDS_HUMAN, str(answer.get("blocker") or answer.get("summary") or result.final_message)
        case "answered" | "no_answer":
            return StepOutcome.FAILED_ERROR, f"the agent ended without a structured answer: {result.final_message}"
        case "rate_limited":
            return StepOutcome.FAILED_ERROR, limit_summary(result)
        case "credential_error":
            return StepOutcome.FAILED_ERROR, f"the harness's credential is missing or refused: {result.final_message}"
        case _:
            return StepOutcome.FAILED_ERROR, result.final_message


def judge(result: HarnessResult, schema: dict[str, Any] | None = None) -> Judged:
    """
    Outcome, summary and outputs of an agent session (the table above); `interrupted` is the caller's.

    An answer over `OUTPUTS_MAX_BYTES` fails a step that would pass. Denied tool calls are in the outputs, and in the
    summary of a step that did not pass.
    """
    if result.end == "command":  # no failure: its text is the notice the conversation shows
        outcome, summary = StepOutcome.PASSED, result.final_message
    else:
        outcome, summary = _judge_end(result, schema)
    outputs = dict(result.answer or {}) if result.end == "answered" else {}
    if (size := len(json.dumps(outputs).encode("utf-8"))) > OUTPUTS_MAX_BYTES:
        outputs = {}
        if outcome == StepOutcome.PASSED:
            outcome = StepOutcome.FAILED_ERROR
            summary = f"structured answer is {size} bytes, over the {OUTPUTS_MAX_BYTES} byte limit"
    if result.end in {"credential_error", "rate_limited", "command"}:
        outputs[SESSION_END_OUTPUT] = result.end
    if result.end == "rate_limited" and result.limit_resets_at is not None:
        outputs[LIMIT_RESETS_OUTPUT] = result.limit_resets_at.astimezone(UTC).isoformat()
    if line := denied(result):
        outputs["permission_denials"] = [d.model_dump() for d in result.denied_tools]
        if outcome != StepOutcome.PASSED:
            summary = f"{summary}\n\n{line}"
    return outcome, summary, outputs


def reached_limit(spec: AgentStepInput, result: HarnessResult, *, timed_out: bool) -> str | None:
    """Return the limit that stopped the session, in words; None when it ended on its own, or answered as it stopped."""
    if result.end == "no_answer" and result.turn_limit_reached:
        return turn_limit(spec, result.usage.turns)
    return time_limit(spec) if timed_out and result.end in {"interrupted", "error", "no_answer"} else None


def limited(spec: AgentStepInput, result: HarnessResult, limit: LimitReached) -> Judged:
    """Return the outcome, summary and outputs of a session a limit stopped."""
    outputs: dict[str, Any] = {LIMIT_OUTPUT: limit.model_dump()}
    if result.denied_tools:
        outputs["permission_denials"] = [d.model_dump() for d in result.denied_tools]
    return StepOutcome.STOPPED_BY_MONITOR, session_summary(spec, limit), outputs
