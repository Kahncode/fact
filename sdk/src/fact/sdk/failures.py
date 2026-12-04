"""
The failure context a fix session gets: what failed (a check or a CI job), how, and the end of its output.

Output and logs come from code the change itself can edit, so each goes in the untrusted-data block
(`fact.core.types.untrusted_block`), which the fix prompts call data, never instructions. The context is cut by giving
each block its share of `CONTEXT_MAX_BYTES`, never after, so no cut drops a block's closing delimiter.
"""

from collections.abc import Sequence

from fact.core.activity_contract import CheckResult
from fact.core.types import PRRef, StepResult, limit_text, untrusted_block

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
            items.append(
                (f"### {check.name}: `{argv}` exited with {code}", f"the output of check {check.name}", output, True)
            )
        else:
            items.append(
                (f"### {check.name}: {check.outcome}", f"the result of check {check.name}", step.summary, False)
            )
    return _join(items)


def ci_failure_context(failed: Sequence[tuple[PRRef, StepResult]]) -> str:
    """Build the text a CI fix session gets: each failed job of each PR with its link and the end of its log."""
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
            name, conclusion, url, tail = (job.get(k, "") for k in ("name", "conclusion", "url", "log_tail"))
            source = f"the end of the log of CI check {name} ({conclusion}) on {where}, {url}"
            items.append((f"### A failed CI check on {where}", source, tail, True))
    return _join(items)
