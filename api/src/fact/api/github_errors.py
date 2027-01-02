"""What an answer says when GitHub refuses a call or cannot be reached (`docs/spec/ui.md`, The UI is the product)."""

from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

import httpx
from fact.core.github import GitHubError
from fact.core.logging import get_logger
from fastapi import HTTPException

log = get_logger(__name__)


def reason_of(exc: BaseException) -> str:
    """Return the exception's text, or its class name when it has none (an `httpx` timeout often has none)."""
    return str(exc) or type(exc).__name__


@contextmanager
def github_or_502(what: str) -> Generator[None]:
    """Answer 502 with `<what>: <reason>` when GitHub refuses a call inside or cannot be reached."""
    try:
        yield
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("github_call_failed", what=what, error=reason_of(exc))
        raise HTTPException(HTTPStatus.BAD_GATEWAY, f"{what}: {reason_of(exc)}") from exc
