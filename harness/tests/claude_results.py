"""What the harness reads of a whole Claude Code session, for the tests."""

from collections.abc import Iterable
from typing import Any

from fact.harness.claude_code.collector import ClaudeResult, Collector


def result_from_messages(
    messages: Iterable[dict[str, Any]], exit_code: int, stderr: str = "", *, fresh: bool = True
) -> ClaudeResult:
    """Collect the stream's messages as `fact-harness` does, then build the session's result."""
    collector = Collector(fresh=fresh)
    for message in messages:
        collector.add(message)
    return collector.build(exit_code, stderr)
