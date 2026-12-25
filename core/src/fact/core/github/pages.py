"""Read a GitHub REST list whole, every page of it, or fail: nothing is judged from part of a list."""

from typing import Any

import httpx

PER_PAGE = 100  # GitHub's largest page
MOST = 10_000  # items: far more than any list fact reads should hold


class GitHubListTooLongError(Exception):
    """A GitHub list holds more items than fact reads: it was not read whole, so nothing of it is returned."""


def _next_page(response: httpx.Response, url: httpx.URL, found: int) -> httpx.URL | None:
    """
    Return the URL of the page after `url`: the `Link` header's, which alone carries a cursor, else by number.

    A full page without the header is followed by number too: the header kept with an `ETag`
    (`fact.core.github.etags`) may be from before the list grew past it.
    """
    if linked := response.links.get("next", {}).get("url"):
        return httpx.URL(linked)
    if found < PER_PAGE or "after" in url.params:
        return None
    return url.copy_set_param("page", int(url.params.get("page", "1")) + 1)


async def pages(client: httpx.AsyncClient, path: str, *, key: str | None = None, most: int = MOST) -> list[Any]:
    """
    GET every page of the list at `path` (which may hold a query), its items at the top level or under `key`.

    More than `most` items raises `GitHubListTooLongError`.
    """
    items: list[Any] = []
    url: httpx.URL | None = httpx.URL(path).copy_set_param("per_page", PER_PAGE)
    while url is not None:
        response = await client.get(url)
        body = response.json()
        found = body if key is None else body[key]
        items.extend(found)
        if len(items) > most:
            msg = f"GitHub list {url.path} holds more than the {most} items fact reads"
            raise GitHubListTooLongError(msg)
        url = _next_page(response, url, len(found))
    return items
