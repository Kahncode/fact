"""What an answer says of a GitHub call that failed (`fact.api.github_errors`)."""

import httpx
import pytest
from fact.api.github_errors import reason_of


@pytest.mark.parametrize(
    ("error", "reason"),
    [(httpx.ConnectError("no route to host"), "no route to host"), (httpx.ReadTimeout(""), "ReadTimeout")],
)
def test_the_reason_is_the_errors_text_or_its_class_name_when_it_has_none(error: Exception, reason: str) -> None:
    assert reason_of(error) == reason
