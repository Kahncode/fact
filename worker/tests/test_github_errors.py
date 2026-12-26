"""The one rule for which of GitHub's refusals fail an activity for good."""

import httpx
import pytest
from fact.core.github.client import error_for
from fact.worker.github_errors import raise_for_github
from temporalio.exceptions import ApplicationError


@pytest.mark.parametrize(
    ("status", "message", "headers", "final"),
    [
        (401, "Bad credentials", {}, True),
        (403, "Resource not accessible by integration", {}, True),
        (404, "Not Found", {}, True),
        (410, "Issues has been disabled in this repository", {}, True),
        (422, "Validation Failed", {}, True),
        (403, "", {"Retry-After": "60"}, False),
        (403, "", {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"}, False),
        (403, "You have exceeded a secondary rate limit.", {}, False),
        (429, "", {}, False),
        (502, "", {}, False),
    ],
)
def test_only_a_refusal_a_retry_would_repeat_is_final(
    status: int,
    message: str,
    headers: dict[str, str],
    final: bool,  # noqa: FBT001
) -> None:
    request = httpx.Request("GET", "https://api.github.com/repos/acme/widget")
    error = error_for(httpx.Response(status, json={"message": message}, headers=headers, request=request))
    if not final:
        raise_for_github(error)  # returns: the caller retries or skips
        return
    with pytest.raises(ApplicationError) as caught:
        raise_for_github(error)
    assert caught.value.non_retryable
