"""The upgrade's API client (`fact.cli.upgrade_api`) starting a task again: a start the API refuses, one it cannot answer."""

import httpx
import pytest
from fact.cli import api_client
from fact.cli.upgrade_api import HttpUpgradeApi, UpgradeApiError


@pytest.mark.parametrize("answer", [404, 409, 422])
def test_the_api_client_takes_a_start_refused_by_the_api_as_refused(
    monkeypatch: pytest.MonkeyPatch, answer: int
) -> None:
    bodies: list[bytes] = []

    def reply(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content.replace(b" ", b""))
        return httpx.Response(answer, json={"detail": "cannot start"})

    transport = httpx.MockTransport(reply)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    assert HttpUpgradeApi().start("gh:o/acme#1", "acme", restart_of="r1") == '{"detail":"cannot start"}'
    assert b'"restart_of":"r1"' in bodies[0]


def test_the_api_client_raises_on_a_start_the_api_could_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda _request: httpx.Response(502, text="Temporal refused the start"))
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    with pytest.raises(UpgradeApiError, match="502"):
        HttpUpgradeApi().start("gh:o/acme#1", "acme")
