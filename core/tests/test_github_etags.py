"""Conditional GETs: a repeated GET sends the last ETag, and a 304 hands back the kept body."""

import hashlib
import json

import httpx
from fact.core.github import ETagCache, github_client


class Resource:
    """One GitHub resource with a body that changes on demand, answering 304 to a matching `If-None-Match`."""

    def __init__(self, body: object) -> None:
        self.body = body
        self.sent: list[str | None] = []  # If-None-Match of each request
        self.not_modified = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        etag = f'W/"{hashlib.sha256(json.dumps(self.body).encode()).hexdigest()}"'
        self.sent.append(request.headers.get("If-None-Match"))
        if request.headers.get("If-None-Match") == etag:
            self.not_modified += 1
            return httpx.Response(304, headers={"ETag": etag})
        return httpx.Response(200, json=self.body, headers={"ETag": etag})


async def _poll(cache: ETagCache, resource: Resource) -> object:
    """One poll, on a client of its own as each activity poll opens one."""
    transport = cache.wrap(httpx.MockTransport(resource.handle))
    async with github_client("t", api_url="https://gh.test", transport=transport) as client:
        return (await client.get("/repos/acme/widget/pulls/7")).json()


async def test_an_unchanged_resource_is_answered_from_the_cache() -> None:
    cache, resource = ETagCache(), Resource({"state": "open"})

    assert await _poll(cache, resource) == {"state": "open"}
    assert await _poll(cache, resource) == {"state": "open"}

    assert resource.sent[0] is None
    assert resource.sent[1] is not None
    assert resource.not_modified == 1


async def test_a_changed_resource_is_read_again_and_kept() -> None:
    cache, resource = ETagCache(), Resource({"state": "open"})
    await _poll(cache, resource)

    resource.body = {"state": "closed"}
    assert await _poll(cache, resource) == {"state": "closed"}
    assert await _poll(cache, resource) == {"state": "closed"}

    assert resource.not_modified == 1  # only the third poll, against the new ETag
