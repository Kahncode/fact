"""The CLI's HTTP client for the API, its calls and errors, and the plain tables its commands print."""

from collections.abc import Sequence
from typing import Any

import httpx
import typer
from fact.core.http_retry import CLI_POLICY, RetryPolicy, RetryTransport
from fact.core.local_auth import auth_headers
from fact.core.settings import get_settings

HTTP_TIMEOUT_S = 10.0
API = "/api/v1"


def make_client(policy: RetryPolicy | None = CLI_POLICY) -> httpx.Client:
    """
    HTTP client for the API, retrying a few seconds while it restarts (`CLI_POLICY`); `None` for a single attempt.

    Every call carries `fact dev`'s token (`fact.core.local_auth`): the CLI operates the machine `fact dev` runs on.

    Tests replace this to inject an `httpx.MockTransport`.
    """
    transport = RetryTransport(policy) if policy is not None else None
    settings = get_settings()
    headers = auth_headers(settings)
    return httpx.Client(base_url=settings.api_url, timeout=HTTP_TIMEOUT_S, headers=headers, transport=transport)


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(1)


def call_api(method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
    """
    Call the API and return its JSON; HTTP errors come back as `httpx.HTTPStatusError` for the caller to read.

    The client retries for a few seconds while the API restarts (`make_client`); still unreachable, it fails.
    """
    with make_client() as client:
        try:
            response = client.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            msg = f"cannot reach the API at {client.base_url} ({e}). Is `fact dev` running?"
            raise _fail(msg) from e
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as e:
        msg = f"unexpected API response: {response.text[:200]}"
        raise _fail(msg) from e


def _detail(e: httpx.HTTPStatusError) -> Any:  # noqa: ANN401
    try:
        return e.response.json().get("detail", e.response.text)
    except ValueError, AttributeError:
        return e.response.text


def api_error(e: httpx.HTTPStatusError) -> typer.Exit:
    return _fail(f"API answered {e.response.status_code}: {_detail(e)}")


def format_table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip() for row in [header, *rows]]
    return "\n".join(lines)
