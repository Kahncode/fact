"""A Codex session's result by the protocol: how it ended, its answer, its usage and its session file."""

from pathlib import Path

from fact.core.harness_protocol import HarnessRequest, HarnessResult, SessionEnd
from fact.core.subscription_usage import SubscriptionUsage
from fact.core.types import Usage
from fact.harness.codex import sessions
from fact.harness.codex.login import SIGN_IN_AGAIN, LoginFailure, failure_of
from fact.harness.codex.schema import answer_from
from fact.harness.codex.stream import CREDENTIAL_RE, LIMIT_RE, Collector
from fact.harness.codex.usage_windows import limit_reset, subscription_windows


def _stopped(collector: Collector, exit_code: int, stderr: str) -> str:
    """Return what Codex said stopped the session, "" when nothing did."""
    return collector.failure or (stderr if exit_code != 0 or not collector.turns_completed else "")


def login_failure(collector: Collector, exit_code: int, stderr: str) -> LoginFailure | None:
    """Return what a failed refresh of the login that stopped the session asks for; None when none did."""
    return failure_of(_stopped(collector, exit_code, stderr))


def session_end(collector: Collector, answer: dict | None, exit_code: int, stderr: str) -> SessionEnd:
    """How the session ended, from the fixed set: its answer, else what stopped it, its key or a limit first."""
    if collector.turns_completed and answer is not None:
        return "answered"
    stopped = _stopped(collector, exit_code, stderr)
    login = login_failure(collector, exit_code, stderr)
    if login == "refused" or (login is None and CREDENTIAL_RE.search(stopped)):
        return "credential_error"
    if login is not None:
        return "error"
    if LIMIT_RE.search(stopped):
        return "rate_limited"
    if collector.turns_completed and exit_code == 0:
        return "no_answer"
    return "error"


def protocol_result(  # noqa: PLR0913 - a resume's earlier usage is keyword-only
    collector: Collector,
    request: HarnessRequest,
    home: Path,
    exit_code: int,
    stderr: str = "",
    *,
    earlier: sessions.Earlier | None = None,
) -> HarnessResult:
    """
    Return the protocol's result: tokens from the last completed turn, turns, peak context and cost from the session file.

    `earlier` is what a resumed session's file held before this invocation: only what came after it counts.
    """
    session_id = collector.session_id
    path = sessions.session_file(home, session_id) if session_id else None
    recorded = sessions.rollout_usage(path, earlier)
    if collector.usage is not None:
        usage = sessions.tokens(sessions.since(collector.usage, earlier))
    elif recorded is not None and recorded.turns:
        usage = recorded.model_copy(update={"partial": True})  # cut short: what its calls recorded
    else:
        usage = Usage()
    if recorded is not None:
        own = recorded.model_dump(include={"turns", "peak_context_tokens", "cost_usd"})
        usage = usage.model_copy(update=own)
    elif collector.turns_completed:
        usage = usage.model_copy(update={"turns": collector.turns_completed})
    answer = (
        answer_from(collector.last_message, request.answer_schema)
        if collector.last_message is not None and request.answer_schema is not None
        else None
    )
    end = session_end(collector, answer, exit_code, stderr)
    windows = subscription_windows(home, path, earlier)
    final = collector.last_message if end in {"answered", "no_answer"} else None
    if end == "answered":  # with `--output-schema` the last message is the answer: the text before it is the reply
        final = collector.previous_message or final
    final = final or collector.failure or stderr.strip() or f"codex exited with code {exit_code} without an answer"
    if login_failure(collector, exit_code, stderr) == "replaced":  # waited for, and nothing replaced it
        final = f"{final} No other session's refresh replaced the login since: {SIGN_IN_AGAIN}."
    return HarnessResult(
        end=end,
        answer=answer if end == "answered" else None,
        final_message=final,
        session_id=session_id,
        session_files=[str(path)] if path is not None else [],
        usage=usage,
        limit_resets_at=limit_reset(windows) if end == "rate_limited" else None,
        usage_windows=SubscriptionUsage(codex=windows),
        denied_tools=collector.denials,
        served_model=sessions.rollout_model(path, earlier),
        detail=(
            f"{collector.turns_completed} turn(s) completed, {usage.turns or 0} model calls,"
            f" peak context {usage.peak_context_tokens} tokens, exit code {exit_code}"
        ),
    )
