"""
The request id that follows a call across fact's own services: the `X-Request-ID` header.

The API binds it to its log context (`fact.api.middleware.RequestIdMiddleware`); `forward_request_id` sends the bound
one on the HTTP calls made while it is.
"""

from collections.abc import Awaitable, Callable

import httpx
from structlog.contextvars import get_contextvars

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_KEY = "request_id"  # its name in the log context


def _origin(url: httpx.URL) -> tuple[str, str, int | None]:
    return url.scheme, url.host, url.port


def forward_request_id(api_url: str) -> Callable[[httpx.Request], Awaitable[None]]:
    """
    Return an `httpx.AsyncClient` request hook that sends the bound request id to the API at `api_url`, and only there.

    A client of the API also sends files to presigned storage URLs, which are another company's (`fact.worker.presigned`).
    """
    api = _origin(httpx.URL(api_url))

    async def hook(request: httpx.Request) -> None:
        request_id = get_contextvars().get(REQUEST_ID_KEY)
        if request_id and _origin(request.url) == api:
            request.headers.setdefault(REQUEST_ID_HEADER, request_id)

    return hook
