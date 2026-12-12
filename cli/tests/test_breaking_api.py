"""The breaking upgrade's API client (`fact.cli.upgrade_api`): open runs, read page by page, and a refused start."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fact.cli import api_client
from fact.cli.breaking import REASON
from fact.cli.upgrade_api import RUNS_PAGE, HttpUpgradeApi, OpenRun


def test_the_api_client_reads_open_runs_and_takes_a_refused_start_as_done(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/projects":  # the registry
            return httpx.Response(200, json=[{"name": "acme"}])
        if request.method == "GET" and request.url.path == "/api/v1/runs":
            status = request.url.params["status"]
            return httpx.Response(200, json=[{"id": "r1", "task_key": "gh:o/acme#1"}] if status == "waiting" else [])
        return httpx.Response(409, json={"detail": "gh:o/acme#1 already has an active run"})

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )
    api = HttpUpgradeApi()

    assert api.open_runs() == [OpenRun("r1", "gh:o/acme#1", "acme")]
    assert api.start("gh:o/acme#1", "acme") == '{"detail":"gh:o/acme#1 already has an active run"}'
    api.stop("r1", REASON)  # already ended: nothing more to do


def test_the_api_client_pages_past_a_full_page_without_skipping_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    waiting = [
        {"id": f"r{n}", "task_key": f"gh:o/acme#{n}", "created_at": (t0 - timedelta(minutes=n)).isoformat()}
        for n in range(RUNS_PAGE + 1)
    ]  # newest first, as the API lists them
    pages: list[dict[str, str]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/projects":  # the registry
            return httpx.Response(200, json=[{"name": "acme"}])
        params = dict(request.url.params)
        if params["status"] != "waiting":
            return httpx.Response(200, json=[])
        pages.append(params)
        until = datetime.fromisoformat(params["until"]) if "until" in params else None
        rows = [r for r in waiting if until is None or datetime.fromisoformat(r["created_at"]) < until]
        page = rows[int(params.get("offset", 0)) :][: int(params["limit"])]
        waiting.pop(0)  # a run finishes between two pages: an offset would now skip one
        return httpx.Response(200, json=page)

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )

    found = HttpUpgradeApi().open_runs()

    assert sorted(r.run_id for r in found) == sorted(f"r{n}" for n in range(RUNS_PAGE + 1))
    assert [p.get("until") is None for p in pages] == [True, False]  # a full page, then a short one after it
