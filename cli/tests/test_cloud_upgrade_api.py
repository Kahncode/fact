"""The cloud upgrade's API client (`fact.cli.upgrade_api`): the runs on older versions, each restart, a refused start."""

from datetime import UTC, datetime

import httpx
import pytest
from fact.cli import api_client
from fact.cli.cloud_upgrade import REASON
from fact.cli.upgrade_api import HttpUpgradeApi, OpenRun, Restart, UpgradeApiError, UpgradeRun
from follow_fakes import NEW, OLD


def test_the_api_client_reads_the_runs_and_records_each_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, bytes]] = []
    restart = {"cause": "long_wait", "stop_at": "2026-12-01T12:00:00Z", "forced_at": None, "done_at": None}
    row = {
        "run_id": "r1",
        "project": "acme",
        "task_key": "gh:o/acme#1",
        "status": "waiting",
        "outcome": None,
        "factory_sha": OLD[:12],
        "superseded_at": "2026-12-01T11:00:00Z",
        "long_wait": True,
        "restart": restart | {"note": None},
    }

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        if request.method == "GET":
            return httpx.Response(200, json={"now": "2026-12-01T12:01:00Z", "factory_sha": NEW, "runs": [row]})
        return httpx.Response(200, json=restart | {"note": None})

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )
    api = HttpUpgradeApi()

    found = api.upgrade_runs()
    api.record_restart("r1", "long_wait")
    api.update_restart("r1", forced=True)
    api.stop("r1", REASON, force=True)

    assert (found.now, found.factory_sha) == (datetime(2026, 12, 1, 12, 1, tzinfo=UTC), NEW)
    assert found.runs == [
        UpgradeRun(
            OpenRun("r1", "gh:o/acme#1", "acme"),
            "waiting",
            None,
            OLD[:12],
            datetime(2026, 12, 1, 11, tzinfo=UTC),
            long_wait=True,
            restart=Restart("long_wait", datetime(2026, 12, 1, 12, tzinfo=UTC), None),
        )
    ]
    assert [(m, p) for m, p, _ in calls[1:]] == [
        ("POST", "/api/v1/upgrade/runs/r1/restart"),
        ("PATCH", "/api/v1/upgrade/runs/r1/restart"),
        ("POST", "/api/v1/runs/r1/stop"),
    ]
    assert b'"force":true' in calls[-1][2].replace(b" ", b"")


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

    assert HttpUpgradeApi().start("gh:o/acme#1", "acme", handoff=False) == '{"detail":"cannot start"}'
    assert b'"handoff":false' in bodies[0]


def test_the_api_client_raises_on_a_start_the_api_could_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda _request: httpx.Response(502, text="Temporal refused the start"))
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    with pytest.raises(UpgradeApiError, match="502"):
        HttpUpgradeApi().start("gh:o/acme#1", "acme")
