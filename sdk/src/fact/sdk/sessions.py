"""
When `AgentSteps.session` resumes an agent session: decisions made from a step's result or its activity failure.

A session is resumed at most `MAX_RESUMES` times per `agent` call, and only when either:

- the worker stopped or died during the session (the agent did not fail, fact did), or
- the agent answered `blocked` with `retryable: true`, after `RESUME_DELAY`.

Separately, a step that ended `failed_error` (no structured answer, a harness error, an oversized answer) is tried
once more (`MAX_ERROR_RETRIES`): its session resumed when it has one, else started over. One more try costs less than
the run that the scheduler would start again from a fresh clone.

A step the account's usage limit refused (`outputs.session_end` `rate_limited`) is none of these: the run waits for the
reset and resumes the session, counting no retry (`fact.sdk.pool_holds`). A session whose harness found its credential
missing or refused (`outputs.session_end` `credential_error`) is a runner configuration error: it takes no retry either,
its pool is paused, and the session goes on in another, or once a person resumed it
(`fact.sdk.runner_configuration`).

A session that answered `blocked` with a `question` or a `blocker` is resumed once a person answered it (`fact.sdk.asking`, through
`AgentSteps.session`), as many times as it asks; this is not a resume these rules count.

A caller may take a blocked answer back before either (`hand_back`, a CI fix's temporary cause: `fact.sdk.ci_reruns`):
the session is then neither resumed nor asked about, and its result marked `handed_back` goes to the caller. The hand
back may instead return the result with a note for the person (why it could not take it): it is asked at once.

A session its step's time or turn limit stopped is resumed while it makes progress, which these rules do not count either
(`fact.sdk.session_limits`).

Everything else (a session the limit's guard ended, a blocked answer that is neither retryable nor asks a person) is final.
"""

from collections.abc import Awaitable, Callable
from datetime import timedelta

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError, TimeoutType
from temporalio.exceptions import TimeoutError as TemporalTimeoutError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import AGENT_INTERRUPTED
    from fact.core.enums import StepOutcome
    from fact.core.harness_protocol import SESSION_END_OUTPUT
    from fact.core.types import StepResult

MAX_RESUMES = 1
MAX_ERROR_RETRIES = 1  # per `agent` call, counted apart from `MAX_RESUMES`
RESUME_DELAY = timedelta(minutes=2)  # a durable timer: a temporary problem gets time to pass
INTERRUPTED = "the fact worker running it stopped."
# the session ends no error retry takes: both wait instead, for a person's fix of the machine and for the limit's reset
FINAL_OR_WAITING = ("credential_error", "rate_limited")
HANDED_BACK = "handed_back"  # a blocked result its caller took back: no resume, no person asked
# what a caller does with a blocked result: None leaves it to the session's rules; a result replaces it, never resumed
HandBack = Callable[[StepResult], Awaitable[StepResult | None]]


def handed_back(result: StepResult) -> bool:
    """Return whether the caller took this blocked result back (`HandBack`): no person is asked about it."""
    return result.outputs.get(HANDED_BACK) is True


def interrupted_session(exc: ActivityError) -> str | None:
    """Return the session id to resume when the worker stopped (or died) during an agent step, else None."""
    cause = exc.cause
    if isinstance(cause, ApplicationError) and cause.type == AGENT_INTERRUPTED:
        details = list(cause.details)
    elif isinstance(cause, TemporalTimeoutError) and cause.type == TimeoutType.HEARTBEAT:
        details = list(cause.last_heartbeat_details)[1:]  # heartbeats carry (progress, session_id)
    else:
        return None
    session = details[0] if details else None
    return session if isinstance(session, str) and session else None


def retry_reason(result: StepResult) -> str | None:
    """Return why the agent says a later attempt may succeed, or None when its result is final."""
    if result.outcome != StepOutcome.NEEDS_HUMAN or result.outputs.get("retryable") is not True:
        return None
    if not result.session_id:
        return None
    return str(result.outputs.get("blocker") or result.summary)


def error_retry_context(result: StepResult) -> str | None:
    """Return the context to try a `failed_error` step again with, or None when its result is not one."""
    if result.outcome != StepOutcome.FAILED_ERROR or result.outputs.get(SESSION_END_OUTPUT) in FINAL_OR_WAITING:
        return None
    return (
        f"your previous attempt ended in an error: {result.summary}\n\n"
        "Finish the work, wait for every background command and subagent you started, then give your structured"
        " final answer."
    )
