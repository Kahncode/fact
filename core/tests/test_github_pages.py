"""GitHub lists are read whole, or fail (`fact.core.github.pages`)."""

import httpx
import pytest
from fact.core.github import github_client
from fact.core.github.checks import list_checks
from fact.core.github.pages import PER_PAGE, GitHubListTooLongError, pages

API = "https://gh.test"


def _listing(items: list[dict], *, key: str | None = None, link: bool = True) -> httpx.MockTransport:
    """Serve `items` page by page, with GitHub's `Link` header unless `link` is off."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/check-runs"):
            return httpx.Response(200, json={"total_count": 0, "check_runs": []})
        size = int(request.url.params["per_page"])
        page = int(request.url.params.get("page", "1"))
        body = items[(page - 1) * size : page * size]
        headers = {}
        if link and page * size < len(items):
            # GitHub names the repository by its numeric id in `Link`
            linked = request.url.copy_with(path=request.url.path.replace("/repos/acme/app/", "/repositories/1300192/"))
            headers["Link"] = f'<{linked.copy_set_param("page", page + 1)}>; rel="next"'
        return httpx.Response(200, json=body if key is None else {key: body}, headers=headers)

    return httpx.MockTransport(handle)


async def test_a_failing_commit_status_on_the_second_page_is_read() -> None:
    statuses = [{"context": f"check-{n}", "state": "success"} for n in range(150)]
    statuses[120]["state"] = "failure"

    async with github_client("tok", api_url=API, transport=_listing(statuses, key="statuses")) as client:
        checks = await list_checks(client, "acme/app", "abc")

    assert len(checks) == len(statuses)
    assert [c.name for c in checks if c.failed] == ["check-120"]


async def test_a_list_over_its_limit_fails_naming_it() -> None:
    items = [{"id": n} for n in range(PER_PAGE + 1)]

    async with github_client("tok", api_url=API, transport=_listing(items)) as client:
        with pytest.raises(GitHubListTooLongError, match="/repos/acme/app/labels"):
            await pages(client, "/repos/acme/app/labels", most=PER_PAGE)


async def test_a_full_page_without_a_link_header_is_followed_by_the_next_page() -> None:
    """The headers kept with an `ETag` may be from before the list grew past its first page."""
    items = [{"id": n} for n in range(PER_PAGE + 1)]

    async with github_client("tok", api_url=API, transport=_listing(items, link=False)) as client:
        assert await pages(client, "/repos/acme/app/issues?state=open") == items
