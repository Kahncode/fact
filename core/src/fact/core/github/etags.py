"""
Conditional GETs for polling: a GET repeated with the same URL sends the last `ETag` in `If-None-Match`.

GitHub answers an unchanged resource `304 Not Modified`, which costs no rate limit; the cache then hands the caller the
body it kept, as a `200`, so code reading the response does not change. One `ETagCache` lives for one polling loop
(an activity call): losing it on a restart only costs one full call.
"""

from dataclasses import dataclass

import httpx

NOT_MODIFIED = 304
_FRAMING = frozenset({"content-encoding", "content-length", "transfer-encoding"})


@dataclass(frozen=True)
class _Kept:
    etag: str
    headers: httpx.Headers
    content: bytes


class ETagCache:
    """The last ETag and body of each GET URL seen through `wrap`ped transports."""

    def __init__(self) -> None:
        self._kept: dict[str, _Kept] = {}

    def wrap(self, inner: httpx.AsyncBaseTransport | None) -> httpx.AsyncBaseTransport:
        return _ETagTransport(inner or httpx.AsyncHTTPTransport(), self._kept)


class _ETagTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport, kept: dict[str, _Kept]) -> None:
        self._inner = inner
        self._kept = kept

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            return await self._inner.handle_async_request(request)
        key = str(request.url)
        kept = self._kept.get(key)
        if kept:
            request.headers["If-None-Match"] = kept.etag
        response = await self._inner.handle_async_request(request)
        if kept and response.status_code == NOT_MODIFIED:
            await response.aclose()
            return httpx.Response(200, headers=kept.headers, content=kept.content, request=request)
        etag = response.headers.get("ETag")
        if response.status_code == httpx.codes.OK and etag:
            content = await response.aread()  # decoded, so the framing headers no longer apply
            headers = httpx.Headers({k: v for k, v in response.headers.items() if k.lower() not in _FRAMING})
            self._kept[key] = _Kept(etag, headers, content)
            return httpx.Response(200, headers=headers, content=content, request=request)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()
