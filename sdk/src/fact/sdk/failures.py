"""
The failure context a fix session gets: what failed (a check or a CI job), how, and the end of its output.

A CI job gives the excerpt of its log that shows where it failed, and the path of its whole log in the workspace.

Output and logs come from code the change itself can edit, so each goes in the untrusted-data block
(`fact.core.payload_text.untrusted_block`), which the fix prompts call data, never instructions. The context is cut by giving
each block its share of `CONTEXT_MAX_BYTES`, never after, so no cut drops a block's closing delimiter.
"""

from collections.abc import Mapping, Sequence

from fact.core.activity_inputs import CheckResult
from fact.core.payload_text import limit_text, untrusted_block
from fact.core.step_limits import limit_of
from fact.core.types import PRRef, StepResult

CONTEXT_MAX_BYTES = 32 * 1024  # failure context handed to a fix session
HEADING_MAX_BYTES = 512  # room for each failure's heading, outside its block
MAX_SHOWN = 20  # failures shown, each with its share of the context; the rest are only counted


def _join(items: Sequence[tuple[str, str, str, bool]]) -> str:
    """Join each failure's heading and block (source, untrusted text, keep its end), within `CONTEXT_MAX_BYTES`."""
    shown = items[:MAX_SHOWN]
    share = CONTEXT_MAX_BYTES // max(1, len(shown) + 1) - HEADING_MAX_BYTES  # one share left for the count
    parts = [
        f"{limit_text(heading, HEADING_MAX_BYTES)}\n\n{untrusted_block(source, text, share, tail=tail)}"
        for heading, source, text, tail in shown
    ]
    if len(items) > len(shown):
        parts.append(f"### {len(items) - len(shown)} more failures, not shown")
    return "\n\n".join(parts)


def failure_context(failures: Sequence[tuple[CheckResult, StepResult]]) -> str:
    """Build the text a fix session gets: each failed check with its command, exit code and output tail."""
    items: list[tuple[str, str, str, bool]] = []
    for check, step in failures:
        command, code, output = (step.outputs.get(k) for k in ("command", "exit_code", "failure_output"))
        if isinstance(command, list) and isinstance(output, str):
            argv = " ".join(str(a) for a in command)
            limit = limit_of(step.outputs)
            ended = f"exited with {code}" if limit is None else limit.note  # stopped: it has no exit code
            items.append((f"### {check.name}: `{argv}` {ended}", f"the output of check {check.name}", output, True))
        else:
            items.append(
                (f"### {check.name}: {check.outcome}", f"the result of check {check.name}", step.summary, False)
            )
    return _join(items)


def ci_failure_context(failed: Sequence[tuple[PRRef, StepResult]], logs: Mapping[str, str] | None = None) -> str:
    """
    Build the text a CI fix session gets: each failed job of each PR with its link and an excerpt of its log.

    `logs` maps a job's `log_ref` to where its whole log is in the run's workspace (`fact.sdk.ci_logs`), named in its
    heading so the session can read and search it.
    """
    items: list[tuple[str, str, str, bool]] = []
    for pr, step in failed:
        where = f"{pr.repo}#{pr.number} at {pr.head_sha[:12]}"
        jobs = step.outputs.get("failures")
        if not isinstance(jobs, list) or not jobs:
            items.append(
                (f"### CI on {where}: {step.outcome}", f"fact's summary of CI on {where}", step.summary, False)
            )
            continue
        for job in jobs:
            name, conclusion, url, text = (job.get(k, "") for k in ("name", "conclusion", "url", "log_excerpt"))
            source = f"an excerpt of the log of CI check {name} ({conclusion}) on {where}, {url}"
            heading = f"### A failed CI check on {where}"
            if path := (logs or {}).get(job.get("log_ref", "")):
                heading += f"\n\nIts whole log is in the workspace at `{path}`."
            items.append((heading, source, text, True))
    return _join(items)
