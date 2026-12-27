"""
Which refusals of GitHub's are final, for every activity: those a retry would fail the same way.

A plain 403 is permission refused, and final. A 403 that is a rate limit (`GitHubError.rate_limited`), a 429, a 5xx and
any other status are left to the retry policy, or skipped by a poll. An activity that gives a status its own meaning
reads it before asking here.
"""

from fact.core.github import GitHubError
from temporalio.exceptions import ApplicationError

# bad request, bad credentials, permission refused, not found, gone (such as issues disabled), rejected
FINAL_STATUSES = frozenset({400, 401, 403, 404, 410, 422})


def permanent(exc: GitHubError) -> bool:
    """Tell whether a retry would fail the same way."""
    return exc.status_code in FINAL_STATUSES and not exc.rate_limited


def raise_for_github(exc: GitHubError) -> None:
    """Fail the activity for good on a final refusal; return for any other, for the caller to retry or skip."""
    if permanent(exc):
        raise ApplicationError(str(exc), non_retryable=True) from exc
