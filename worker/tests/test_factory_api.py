"""What an activity makes of the factory API's refusal, through `notify`."""

import httpx
import pytest
from fact.core.activity_inputs import NotifyInput
from fact.core.enums import NotificationType
from fact.worker.activities.notify import NotifyActivities
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment


async def _notify(status: int) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(status, text="the run has ended"))
    spec = NotifyInput(
        run_id="r", notification_type=NotificationType.TASK_FILED, title="t", body="b", link="/x", dedupe_key="r:key"
    )
    async with httpx.AsyncClient(transport=transport) as http:
        await ActivityEnvironment().run(NotifyActivities("http://api.test", http).notify, spec)


async def test_a_refusal_fails_the_activity_for_good_and_says_what_was_refused() -> None:
    with pytest.raises(ApplicationError) as caught:
        await _notify(409)
    assert caught.value.non_retryable
    for part in ("r:key", "409", "the run has ended"):
        assert part in str(caught.value)


async def test_a_rate_limit_is_retried_as_an_expected_refusal_never_a_bug() -> None:
    with pytest.raises(ApplicationError) as caught:  # an `ApplicationError` is not reported to Sentry
        await _notify(429)
    assert not caught.value.non_retryable


async def test_a_server_error_is_left_to_the_retry_policy() -> None:
    with pytest.raises(httpx.HTTPStatusError):
        await _notify(503)
