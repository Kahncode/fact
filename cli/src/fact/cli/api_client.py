"""The CLI's HTTP client for the API, and the plain tables its commands print."""

from collections.abc import Sequence

import httpx
from fact.core.http_retry import CLI_POLICY, RetryPolicy, RetryTransport
from fact.core.settings import get_settings

HTTP_TIMEOUT_S = 10.0


def make_client(policy: RetryPolicy | None = CLI_POLICY) -> httpx.Client:
    """
    HTTP client for the API, retrying a few seconds while it restarts (`CLI_POLICY`); `None` for a single attempt.

    Tests replace this to inject an `httpx.MockTransport`.
    """
    transport = RetryTransport(policy) if policy is not None else None
    return httpx.Client(base_url=get_settings().api_url, timeout=HTTP_TIMEOUT_S, transport=transport)


def format_table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip() for row in [header, *rows]]
    return "\n".join(lines)
