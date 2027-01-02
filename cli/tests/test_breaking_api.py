"""The breaking upgrade's API client (`fact.cli.upgrade_api`): open runs, read page by page, and a refused start."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fact.cli import api_client
from fact.cli.breaking import REASON
from fact.cli.upgrade_api import RUNS_PAGE, HttpUpgradeApi, OpenRun

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _row(n: int, status: str = "waiting", *, paused: bool = False) -> dict[str, Any]:
    """Return run `r<n>`, `n` minutes older than `T0`, as the list shows it."""
    return {
        "id": f"r{n}",
        "task_key": f"gh:o/acme#{n}",
        "status": status,
        "paused": {"cause": "no_runner"} if paused else None,
        "created_at": (T0 - timedelta(minutes=n)).isoformat(),
    }


class FakeRuns:
    """`GET /runs` over `rows`, filtered, ordered and paged as the API does; every other write is refused (409)."""

    def __init__(self, rows: list[dict[str, Any]], *, knows_open: bool = True) -> None:
        self.rows, self.knows_open = rows, knows_open  # an older API ignores the `open` filter
        self.listings: list[dict[str, str]] = []
        self.after_page: Callable[[], None] = lambda: None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/projects":  # the registry
            return httpx.Response(200, json=[{"name": "acme"}])
        if request.method != "GET" or request.url.path != "/api/v1/runs":
            return httpx.Response(409, json={"detail": "gh:o/acme#1 already has an active run"})
        params = dict(request.url.params)
        self.listings.append(params)
        rows = sorted((r for r in self.rows if self._listed(r, params)), key=lambda r: r["status"] == "finished")
        page = rows[int(params.get("offset", 0)) :][: int(params["limit"])]
        response = httpx.Response(200, json=page)
        self.after_page()
        return response

    def _listed(self, row: dict[str, Any], params: dict[str, str]) -> bool:
        if "until" in params and datetime.fromisoformat(row["created_at"]) >= datetime.fromisoformat(params["until"]):
            return False
        if self.knows_open and "open" in params and (params["open"] == "true") != (row["status"] != "finished"):
            return False
        # a paused run is listed under `paused` alone, not under its stored status
        return "status" not in params or params["status"] == ("paused" if row["paused"] else row["status"])


def _serve(monkeypatch: pytest.MonkeyPatch, answer: FakeRuns) -> HttpUpgradeApi:
    transport = httpx.MockTransport(answer)
    monkeypatch.setattr(
        api_client, "make_client", lambda _policy: httpx.Client(base_url="http://x", transport=transport)
    )
    return HttpUpgradeApi()


def test_the_api_client_reads_open_runs_and_takes_a_refused_start_as_done(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRuns([_row(1), _row(2, "running", paused=True), _row(3, "queued"), _row(4, "finished")])
    api = _serve(monkeypatch, fake)

    assert api.open_runs() == [OpenRun(f"r{n}", f"gh:o/acme#{n}", "acme") for n in (1, 2, 3)]
    assert len(fake.listings) == 1  # a run that changes status meanwhile is not missed
    assert api.start("gh:o/acme#1", "acme") == '{"detail":"gh:o/acme#1 already has an active run"}'
    api.stop("r1", REASON)  # already ended: nothing more to do


def test_an_older_api_that_lists_every_run_gives_the_open_ones_without_reading_its_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished = [_row(n, "finished") for n in range(2 * RUNS_PAGE)]
    fake = FakeRuns([*finished, _row(2 * RUNS_PAGE, paused=True)], knows_open=False)

    found = _serve(monkeypatch, fake).open_runs()

    assert [r.run_id for r in found] == [f"r{2 * RUNS_PAGE}"]
    assert len(fake.listings) == 1


def test_the_api_client_pages_past_a_full_page_without_skipping_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRuns([_row(n) for n in range(RUNS_PAGE + 1)])  # newest first, as the API lists them
    fake.after_page = lambda: fake.rows[0].update(status="finished")  # an offset would now skip one

    found = _serve(monkeypatch, fake).open_runs()

    assert sorted(r.run_id for r in found) == sorted(f"r{n}" for n in range(RUNS_PAGE + 1))
    assert [p.get("until") is None for p in fake.listings] == [True, False]  # a full page, then a short one after it
