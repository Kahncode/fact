"""
What an activity makes of the factory API's answer to a call (its URL: `fact.core.api_paths.api_path`).

A 4xx is the API's answer to this call, which asking again would not change: it fails the activity for good, 408 included,
which the API gives to no worker's call. A 429 is the exception: Cloudflare, in front of the hosted API, limits the
requests of one address on some paths and answers it for a few seconds, so it is left to the activity's retry policy, as
a 5xx or a network error is. A status with a meaning of its own (a 404 for a row already gone) is read by the caller
before this.
"""

import httpx
from temporalio.exceptions import ApplicationError


def accepted(what: str, response: httpx.Response) -> httpx.Response:
    """Return `response` if the API took the call; `what` names what was asked, for the refusal's message."""
    rate_limited = response.status_code == httpx.codes.TOO_MANY_REQUESTS
    if response.is_client_error:  # an `ApplicationError` is never reported as fact's bug (`fact.worker.error_reports`)
        msg = f"the factory API refused {what}: {response.status_code} {response.text}"
        raise ApplicationError(msg, non_retryable=not rate_limited)
    return response.raise_for_status()
