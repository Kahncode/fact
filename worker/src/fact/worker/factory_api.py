"""
What an activity makes of the factory API's answer to a call (its URL: `fact.core.api_paths.api_path`).

A 4xx is the API's answer to this call, which asking again would not change: it fails the activity for good. A 408 and a
429 are 4xx and final too: the API gives neither to a worker's calls, so one is not its passing state. A 5xx or a network
error is left to the activity's retry policy. A status with a meaning of its own (a 404 for a row already gone) is read
by the caller before this.
"""

import httpx
from temporalio.exceptions import ApplicationError


def accepted(what: str, response: httpx.Response) -> httpx.Response:
    """Return `response` if the API took the call; `what` names what was asked, for the refusal's message."""
    if response.is_client_error:
        msg = f"the factory API refused {what}: {response.status_code} {response.text}"
        raise ApplicationError(msg, non_retryable=True)
    return response.raise_for_status()
